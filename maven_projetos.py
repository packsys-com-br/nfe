#!/usr/bin/env python3
"""Maven: esta máquina, biblioteca (fork) e projetos que usam a biblioteca.

Compartilhado pelo aplicar_patches_git_nfe.sh e pelo aplicar_patches_git_nfse.sh (show_maven_projetos),
chamado na raiz do fork, com:
  --artefato A         artifactId da biblioteca (nfe, nfse); --grupos G1,G2: groupIds aceitos
  --upstream NOME      nome do upstream nos textos (Fincatto, T3W)
  --java-fork N        Java para o qual o fork compila (LOCAL_JAVA_VERSION)
  --tag vX.Y.Z         versão da branch atual; --tag-anterior / --tag-ultima: para comparar os plugins
                       e o Maven mínimo de cada versão (a última = próxima atualização do fork)
  --branch / --branch-anterior   nomes das branches (só para os rótulos)
  --projeto DIR        projeto consumidor (repetível); os módulos (<modules>) entram também
  --json SAIDA         dados estruturados para o relatório HTML (opcional)

Só lê arquivos (pom.xml, .mvn/wrapper, ~/.m2) e roda 'mvn -v'; nada é compilado nem alterado.
  - Esta máquina: versão do Maven e Java usado por ele; última versão publicada do Maven.
  - Biblioteca: plugins do pom.xml do fork, Maven mínimo exigido por eles (prerequisites do pom de
    cada plugin, no ~/.m2 ou no Maven Central), últimas versões e o que mudou entre as versões.
  - Projetos: Java de compilação (release/target), versão da biblioteca, Maven Wrapper, parent,
    plugins; se a versão da biblioteca está no ~/.m2 e para qual Java aquele jar foi compilado
    (o upstream publica para o java.version dele; o fork instala para Java 8).
"""
import argparse
import concurrent.futures
import datetime
import json
import os
import platform
import re
import shutil
import subprocess
import sys
import urllib.request
import xml.etree.ElementTree as ET
import zipfile

AZUL, VERDE, AMARELO, VERMELHO, CINZA, RESET = ("\033[0;34m", "\033[0;32m", "\033[1;33m",
                                                "\033[0;31m", "\033[0;90m", "\033[0m")
CENTRAL = "https://repo.maven.apache.org/maven2"
M2 = os.path.join(os.path.expanduser("~"), ".m2", "repository")
# Biblioteca analisada: definida em main() pelos argumentos --artefato/--grupos/--upstream
ARTEFATO, GRUPOS, UPSTREAM = "nfe", ("com.github.wmixvideo", "com.github.fincatto"), "Fincatto"
CRITICOS = ("maven-compiler-plugin", "maven-war-plugin", "maven-surefire-plugin", "maven-jar-plugin")


def chave(v):
    """'3.9.16' -> (3, 9, 16); estáveis antes de alpha/beta/rc da mesma numeração."""
    return tuple(int(n) for n in re.findall(r"\d+", v or "")[:4]) + ((0,) if re.search(r"(?i)alpha|beta|rc|m\d", v or "") else (1,))


def estavel(v):
    return bool(re.fullmatch(r"\d+(\.\d+)*", v or ""))


def java_major(v):
    """'1.8' / '8' / '${x}' -> 8 / 8 / None."""
    m = re.fullmatch(r"\s*(?:1\.)?(\d+)\s*", v or "")
    return int(m.group(1)) if m else None


def baixar(url, timeout=6):
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "aplicar_patches_git"})
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.read()
    except Exception:
        return None


def git(*args):
    try:
        return subprocess.run(["git", *args], capture_output=True, check=True).stdout.decode("utf-8", "replace")
    except (OSError, subprocess.CalledProcessError):
        return ""


# ------------------------------------------------------------------ leitura de pom
def xml_raiz(texto):
    try:
        raiz = ET.fromstring(texto)
    except (ET.ParseError, TypeError, ValueError):
        return None
    for el in raiz.iter():
        if isinstance(el.tag, str) and "}" in el.tag:
            el.tag = el.tag.split("}", 1)[1]
    return raiz


def txt(el, caminho):
    x = el.find(caminho) if el is not None else None
    return (x.text or "").strip() if x is not None and x.text else ""


def ler_pom(texto):
    """Só o necessário: coordenadas, parent, properties, módulos, dependências e plugins (fora de <profiles>)."""
    raiz = xml_raiz(texto)
    if raiz is None:
        return None
    pai = raiz.find("parent")
    pom = {
        "groupId": txt(raiz, "groupId") or txt(pai, "groupId"), "artifactId": txt(raiz, "artifactId"),
        "version": txt(raiz, "version") or txt(pai, "version"), "packaging": txt(raiz, "packaging") or "jar",
        "parent": {"groupId": txt(pai, "groupId"), "artifactId": txt(pai, "artifactId"), "version": txt(pai, "version"),
                   "relativePath": txt(pai, "relativePath") if pai is not None and pai.find("relativePath") is not None
                   else "../pom.xml"} if pai is not None else None,
        "props": {(p.tag if isinstance(p.tag, str) else ""): (p.text or "").strip()
                  for p in (raiz.find("properties") if raiz.find("properties") is not None else [])},
        "modulos": [(m.text or "").strip() for m in raiz.findall("modules/module")],
        "deps": [], "plugins": {},
    }
    for onde, gerenciada in (("dependencies/dependency", False), ("dependencyManagement/dependencies/dependency", True)):
        for d in raiz.findall(onde):
            pom["deps"].append({"groupId": txt(d, "groupId"), "artifactId": txt(d, "artifactId"),
                                "version": txt(d, "version"), "gerenciada": gerenciada})
    for onde, gerenciado in (("build/pluginManagement/plugins/plugin", True), ("build/plugins/plugin", False)):
        for p in raiz.findall(onde):
            nome = f'{txt(p, "groupId") or "org.apache.maven.plugins"}:{txt(p, "artifactId")}'
            atual = pom["plugins"].setdefault(nome, {"version": "", "config": {}, "declarado": False})
            atual["version"] = txt(p, "version") or atual["version"]
            atual["declarado"] = atual["declarado"] or not gerenciado
            cfg = p.find("configuration")
            for c in ("release", "source", "target"):
                if txt(cfg, c):
                    atual["config"][c] = txt(cfg, c)
    return pom


def pom_do_m2(g, a, v):
    caminho = os.path.join(M2, *g.split("."), a, v, f"{a}-{v}.pom")
    try:
        with open(caminho, "rb") as f:
            return f.read()
    except OSError:
        return None


def cadeia(dir_pom, pom, profundidade=0):
    """[pom, pai, avô...]: pais da mesma pasta (relativePath) ou do ~/.m2 (sem rede)."""
    resultado = [pom]
    pai = pom.get("parent")
    if not pai or profundidade > 8:
        return resultado
    if pai["relativePath"]:
        cam = os.path.normpath(os.path.join(dir_pom, pai["relativePath"]))
        if os.path.isdir(cam):
            cam = os.path.join(cam, "pom.xml")
        if os.path.isfile(cam):
            with open(cam, "rb") as f:
                p = ler_pom(f.read())
            if p and p["artifactId"] == pai["artifactId"]:
                p["local"] = True
                return resultado + cadeia(os.path.dirname(cam), p, profundidade + 1)
    texto = pom_do_m2(pai["groupId"], pai["artifactId"], pai["version"])
    p = ler_pom(texto) if texto else None
    return resultado + (cadeia("", p, profundidade + 1) if p else [])


def resolver(valor, props):
    for _ in range(6):
        novo = re.sub(r"\$\{([^}]+)\}", lambda m: props.get(m.group(1), m.group(0)), valor or "")
        if novo == valor:
            break
        valor = novo
    return valor


def efetivo(cadeia_poms):
    """Junta a cadeia (filho prevalece): properties, plugins (versão/config) e dependências."""
    props, plugins, deps = {}, {}, []
    for p in reversed(cadeia_poms):
        props.update(p["props"])
        props.setdefault("project.version", p["version"])
        for nome, pl in p["plugins"].items():
            atual = plugins.setdefault(nome, {"version": "", "config": {}, "declarado": False, "origem": ""})
            if pl["version"]:
                atual["version"], atual["origem"] = pl["version"], p["artifactId"]
            atual["config"].update(pl["config"])
        deps = p["deps"] + deps
    filho = cadeia_poms[0]
    props["project.version"] = filho["version"]
    props["project.parent.version"] = (filho["parent"] or {}).get("version", "")
    for nome, pl in plugins.items():
        pl["version"] = resolver(pl["version"], props)
        pl["config"] = {k: resolver(v, props) for k, v in pl["config"].items()}
        pl["declarado"] = filho["plugins"].get(nome, {}).get("declarado", False)
    return props, plugins, deps


def java_de_compilacao(props, plugins):
    cfg = plugins.get("org.apache.maven.plugins:maven-compiler-plugin", {}).get("config", {})
    for valor, fonte in ((cfg.get("release"), "release do maven-compiler-plugin"),
                         (props.get("maven.compiler.release"), "maven.compiler.release"),
                         (cfg.get("target"), "target do maven-compiler-plugin"),
                         (props.get("maven.compiler.target"), "maven.compiler.target")):
        if valor:
            valor = resolver(valor, props)
            return java_major(valor), valor, fonte
    return None, "", ""


# ------------------------------------------------------------------ Maven: máquina, Central, ~/.m2
def maven_local():
    mvn = shutil.which("mvn")
    if not mvn:
        return {"versao": "", "home": "", "java": "", "java_major": None, "caminho": ""}
    try:
        saida = subprocess.run([mvn, "-v"], capture_output=True, timeout=60).stdout.decode("utf-8", "replace")
    except (OSError, subprocess.SubprocessError):
        saida = ""
    saida = re.sub(r"\x1b\[[0-9;]*m", "", saida)
    v = re.search(r"Apache Maven (\S+)", saida)
    j = re.search(r"Java version: ([^,\s]+)", saida)
    h = re.search(r"Maven home: (.+)", saida)
    java = j.group(1) if j else ""
    m = re.match(r"(?:1\.)?(\d+)", java)
    return {"versao": v.group(1) if v else "", "home": h.group(1).strip() if h else "", "java": java,
            "java_major": int(m.group(1)) if m else None, "caminho": mvn}


def versoes_publicadas(g, a):
    dados = baixar(f"{CENTRAL}/{g.replace('.', '/')}/{a}/maven-metadata.xml")
    raiz = xml_raiz(dados) if dados else None
    return [(v.text or "").strip() for v in raiz.iter("version")] if raiz is not None else []


def ultimas_maven():
    """{'3': '3.9.x', '4': '4.0.x'}: maior versão estável de cada linha."""
    ult = {}
    for v in versoes_publicadas("org.apache.maven", "apache-maven"):
        if estavel(v) and int(v.split(".")[0]) >= 3 and (v.split(".")[0] not in ult or chave(v) > chave(ult[v.split(".")[0]])):
            ult[v.split(".")[0]] = v
    return dict(sorted(ult.items()))


def info_plugin(nome_versao):
    """(maven mínimo pelo prerequisites do pom do plugin, última versão estável)."""
    nome, versao = nome_versao
    g, a = nome.split(":")
    minimo = ""
    if versao and not versao.startswith("$"):
        def pom_de(gg, aa, vv):
            texto = pom_do_m2(gg, aa, vv) or baixar(f"{CENTRAL}/{gg.replace('.', '/')}/{aa}/{vv}/{aa}-{vv}.pom")
            return texto, (ler_pom(texto) if texto else None)
        texto, pom = pom_de(g, a, versao)
        raiz = xml_raiz(texto) if texto else None
        minimo = txt(raiz, "prerequisites/maven") if raiz is not None else ""
        # Valor em propriedade (ex.: ${mavenVersion.prerequisite}): procura no pom e nos pais (até 3 níveis)
        props = {}
        for _ in range(4):
            if not pom or "${" not in minimo:
                break
            props = {**pom["props"], "project.version": pom["version"], **props}
            minimo = resolver(minimo, props)
            pai = pom["parent"]
            pom = pom_de(pai["groupId"], pai["artifactId"], pai["version"])[1] if pai else None
        m = re.search(r"\d+(?:\.\d+)*", minimo) if "${" not in minimo else None   # '[3.0,)' -> '3.0'
        minimo = m.group(0) if m else ""
    estaveis = [v for v in versoes_publicadas(g, a) if estavel(v)]
    return minimo, max(estaveis, key=chave) if estaveis else ""


def jar_no_m2(versao):
    """{'caminho', 'java' (bytecode), 'data'} da biblioteca instalada no ~/.m2, ou None."""
    for g in GRUPOS:
        jar = os.path.join(M2, *g.split("."), ARTEFATO, versao, f"{ARTEFATO}-{versao}.jar")
        if not os.path.isfile(jar):
            continue
        java = None
        try:
            with zipfile.ZipFile(jar) as z:
                for n in z.namelist():
                    if n.endswith(".class") and not n.startswith("META-INF/"):
                        cab = z.read(n)[:8]
                        java = int.from_bytes(cab[6:8], "big") - 44
                        break
        except (OSError, zipfile.BadZipFile):
            pass
        data = datetime.date.fromtimestamp(os.path.getmtime(jar)).isoformat()
        return {"caminho": jar, "java": java, "data": data}
    return None


def wrapper(dir_projeto):
    cam = os.path.join(dir_projeto, ".mvn", "wrapper", "maven-wrapper.properties")
    try:
        with open(cam, encoding="utf-8", errors="replace") as f:
            m = re.search(r"apache-maven-([\w.-]+?)-bin", f.read())
        return m.group(1) if m else "?"
    except OSError:
        return ""


# ------------------------------------------------------------------ links de download
def url_central(g, a, v=""):
    """Página do artefato no Maven Central (versões, changelog, dependência para o pom)."""
    return f"https://central.sonatype.com/artifact/{g}/{a}" + (f"/{v}" if v else "")


def downloads_maven(versao):
    """Maven completo da versão: .zip (Windows), .tar.gz (macOS/Linux) e a página oficial."""
    base = f"{CENTRAL}/org/apache/maven/apache-maven/{versao}/apache-maven-{versao}-bin"
    principal = (".zip", "Windows") if platform.system() == "Windows" else (".tar.gz", "macOS/Linux")
    outro = (".tar.gz", "macOS/Linux") if principal[0] == ".zip" else (".zip", "Windows")
    return [{"rotulo": f"Maven {versao} {principal[1]} ({principal[0]})", "url": base + principal[0]},
            {"rotulo": f"Maven {versao} {outro[1]} ({outro[0]})", "url": base + outro[0]},
            {"rotulo": "Página de download do Maven", "url": "https://maven.apache.org/download.cgi"}]


def jdk_instalado(major):
    """Caminho do JDK <major> já instalado nesta máquina (macOS: /usr/libexec/java_home), ou ''."""
    if platform.system() != "Darwin":
        return ""
    try:
        r = subprocess.run(["/usr/libexec/java_home", "-F", "-v", "1.8" if major == 8 else str(major)],
                           capture_output=True, timeout=10)
        return r.stdout.decode("utf-8", "replace").strip() if r.returncode == 0 else ""
    except (OSError, subprocess.SubprocessError):
        return ""


def downloads_jdk(major):
    """Instalador do Amazon Corretto <major> (última versão) para esta máquina e a lista de versões."""
    sistema, maq = platform.system(), platform.machine().lower()
    arq = "aarch64" if maq in ("arm64", "aarch64") else "x64"
    sufixo, rotulo = ((f"{arq}-macos-jdk.pkg", f"macOS {'Apple Silicon' if arq == 'aarch64' else 'Intel'} (.pkg)")
                      if sistema == "Darwin" else (f"{arq}-linux-jdk.tar.gz", f"Linux {arq} (.tar.gz)")
                      if sistema == "Linux" else ("x64-windows-jdk.msi", "Windows x64 (.msi)"))
    return [{"rotulo": f"Corretto {major} {rotulo}", "url": f"https://corretto.aws/downloads/latest/amazon-corretto-{major}-{sufixo}"},
            {"rotulo": "Todas as versões do Corretto", "url": f"https://github.com/corretto/corretto-{major}/releases"}]


def javac_minimo(jdk):
    """Menor --release/target que o javac do JDK aceita."""
    if not jdk:
        return None
    return 8 if jdk >= 20 else 7 if jdk >= 12 else 6


# ------------------------------------------------------------------ biblioteca e projetos
def plugins_do_pom(texto):
    pom = ler_pom(texto) if texto else None
    if not pom:
        return {}
    props, plugins, _ = efetivo([pom])
    return {n: p["version"] for n, p in plugins.items()}


def comparar_plugins(antes, depois):
    mud = []
    for n in sorted(set(antes) | set(depois)):
        a, d = antes.get(n, ""), depois.get(n, "")
        if a != d:
            mud.append({"plugin": n.split(":")[1], "antes": a, "depois": d,
                        "situacao": "Adicionado" if not a else "Removido" if not d else "Versão alterada"})
    return mud


def modulos(dir_projeto, rel="", vistos=None):
    """[(pasta, caminho relativo, pom)] do projeto e dos seus módulos, recursivamente."""
    vistos = vistos if vistos is not None else set()
    cam = os.path.join(dir_projeto, "pom.xml")
    real = os.path.realpath(cam)
    if real in vistos or not os.path.isfile(cam):
        return []
    vistos.add(real)
    with open(cam, "rb") as f:
        pom = ler_pom(f.read())
    if not pom:
        return []
    saida = [(dir_projeto, rel, pom)]
    for m in pom["modulos"]:
        saida += modulos(os.path.join(dir_projeto, m), os.path.join(rel, m) if rel else m, vistos)
    return saida


def avaliar_modulo(mod, java_fork, mvn, versao_fork):
    sit = []
    jm = mod["java_major"]
    if mod["lib"] and jm and jm < java_fork:
        sit.append(("erro", f"Compila para Java {jm}: a biblioteca exige Java {java_fork} ou mais novo"))
    minimo = javac_minimo(mvn["java_major"])
    if jm and minimo and jm < minimo:
        sit.append(("erro", f"O Java {mvn['java']} do Maven desta máquina não compila para Java {jm} "
                            f"(mínimo {minimo}); use um JDK mais antigo (JAVA_HOME)"))
    mod["downloads"] = []
    if jm and mvn["java_major"] and jm > mvn["java_major"]:
        instalado = jdk_instalado(jm)
        if instalado:
            sit.append(("erro", f"Compila para Java {jm}, mas o Maven desta máquina usa Java {mvn['java']}: "
                                f"o JDK {jm} já está instalado; rode com JAVA_HOME={instalado}"))
        else:
            sit.append(("erro", f"Compila para Java {jm}, mas o Maven desta máquina usa Java {mvn['java']}: "
                                f"instale um JDK {jm}+ e rode com JAVA_HOME apontando para ele"))
            mod["downloads"] = downloads_jdk(jm)
    if not jm and mod["packaging"] != "pom":
        sit.append(("aviso", "Java de compilação não definido no pom (vale o padrão do maven-compiler-plugin)"))
    exige = mod["maven_minimo"]
    usado = mod["wrapper"] or mvn["versao"]
    if exige and usado and usado != "?" and chave(usado) < chave(exige):
        sit.append(("erro", f"Os plugins exigem Maven {exige}+; "
                            + (f"o Maven Wrapper usa {usado}" if mod["wrapper"] else f"esta máquina tem {usado}")))
    if mod["lib"]:
        v = mod["lib"]["versao"]
        jar = mod["lib"]["m2"]
        if not jar:
            sit.append(("aviso", f"{ARTEFATO} {v} não está no ~/.m2: o Maven baixa a do Maven Central (build do upstream, não a do fork)"
                        if not v.endswith("SNAPSHOT") else f"{ARTEFATO} {v} não está no ~/.m2"))
        elif jar["java"] and jm and jar["java"] > jm:
            sit.append(("erro", f"O {ARTEFATO}-{v}.jar do ~/.m2 foi compilado para Java {jar['java']}, acima do Java {jm} "
                                f"do projeto: reinstale pelo fork (mvn clean install)"))
        if versao_fork and estavel(v) and chave(v) < chave(versao_fork):
            sit.append(("info", f"Usa a biblioteca {v}; o fork está na {versao_fork}"))
    desat = [f'{p["plugin"]} {p["versao"]} → {p["ultima"]}' for p in mod["plugins"]
             if p["plugin"] in CRITICOS and p["versao"] and p["ultima"] and chave(p["versao"]) < chave(p["ultima"])]
    if desat:
        sit.append(("info", "Plugins com versão nova: " + ", ".join(desat)))
    if not any(c in ("erro", "aviso") for c, _ in sit):
        sit.insert(0, ("ok", "Em dia"))
    return [{"cor": c, "texto": t} for c, t in sit]


def main():
    global ARTEFATO, GRUPOS, UPSTREAM
    ap = argparse.ArgumentParser()
    ap.add_argument("--java-fork", type=int, default=8)
    ap.add_argument("--tag", default="")
    ap.add_argument("--tag-anterior", default="")
    ap.add_argument("--tag-ultima", default="")
    ap.add_argument("--branch", default="")
    ap.add_argument("--branch-anterior", default="")
    ap.add_argument("--projeto", action="append", default=[])
    ap.add_argument("--artefato", default=ARTEFATO)
    ap.add_argument("--grupos", default=",".join(GRUPOS))
    ap.add_argument("--upstream", default=UPSTREAM)
    ap.add_argument("--json", default="")
    a = ap.parse_args()
    ARTEFATO, GRUPOS, UPSTREAM = a.artefato, tuple(g for g in a.grupos.split(",") if g), a.upstream

    mvn = maven_local()
    titulo = "Maven: esta máquina, biblioteca e projetos"

    # Biblioteca: pom do fork (cópia de trabalho) e comparações entre as tags
    with open("pom.xml", "rb") as f:
        pom_fork = ler_pom(f.read())
    props_fork, plugins_fork, _ = efetivo([pom_fork])
    versao_fork = re.sub(r"-SNAPSHOT$", "", pom_fork["version"])
    comparacoes = []
    for de, para in ((a.tag_anterior, a.tag), (a.tag, a.tag_ultima)):
        if de and para and de != para:
            comparacoes.append({"de": de, "para": para, "plugins": comparar_plugins(
                plugins_do_pom(git("show", f"{de}:pom.xml")), plugins_do_pom(git("show", f"{para}:pom.xml")))})

    # Requisitos de Maven de cada versão: branch anterior, branch atual e próxima (última publicada)
    versoes = []
    for tag, papel in ((a.tag_anterior, f"branch anterior {a.branch_anterior}".strip()),
                       (a.tag, f"branch atual {a.branch}".strip()),
                       (a.tag_ultima if a.tag_ultima != a.tag else "", f"próxima atualização (última da {UPSTREAM})")):
        if tag:
            ci = None   # JDK da CI do upstream: maven.yml ou o primeiro workflow com java-version
            fluxos = git("ls-tree", "--name-only", f"{tag}:.github/workflows").split()
            for fl in sorted(fluxos, key=lambda n: n not in ("maven.yml", "maven.yaml")):
                ci = re.search(r"java-version:\s*['\"]?([\w.]+)", git("show", f"{tag}:.github/workflows/{fl}"))
                if ci:
                    break
            versoes.append({"tag": tag, "papel": papel, "plugins": plugins_do_pom(git("show", f"{tag}:pom.xml")),
                            "jdk_ci": ci.group(1) if ci else ""})

    # Projetos e módulos
    projetos = []
    for dir_proj in a.projeto:
        proj = {"nome": os.path.basename(dir_proj.rstrip("/")), "dir": dir_proj, "wrapper": wrapper(dir_proj),
                "branch": git("-C", dir_proj, "rev-parse", "--abbrev-ref", "HEAD").strip(), "modulos": []}
        for pasta, rel, pom in modulos(dir_proj):
            cad = cadeia(pasta, pom)
            props, plugins, deps = efetivo(cad)
            jm, jtxt, jfonte = java_de_compilacao(props, plugins)
            # Usa a biblioteca: em <dependencies> (dele ou herdada); a versão pode vir do <dependencyManagement>
            libs = [d for d in deps if d["groupId"] in GRUPOS and d["artifactId"] == ARTEFATO]
            lib = None
            if any(not d["gerenciada"] for d in libs):
                lib = next((d for d in libs if not d["gerenciada"] and d["version"]), None) \
                    or next((d for d in libs if d["version"]), None)
            pai = pom["parent"]
            externo = pai and not (len(cad) > 1 and cad[1].get("local"))
            proj["modulos"].append({
                "modulo": rel or "(raiz)", "artifactId": pom["artifactId"], "packaging": pom["packaging"],
                "java_major": jm, "java": jtxt, "java_fonte": jfonte,
                "lib": {"versao": resolver(lib["version"], props)} if lib else None,
                "parent": f'{pai["groupId"]}:{pai["artifactId"]}:{pai["version"]}' if pai and externo else "",
                "plugins": [{"nome": n, "plugin": n.split(":")[1], "versao": p["version"], "origem": p["origem"]}
                            for n, p in sorted(plugins.items()) if p["declarado"] or n.endswith(CRITICOS)],
                "wrapper": proj["wrapper"],
            })
        projetos.append(proj)

    # Consultas ao Central em paralelo: plugins (prerequisites/última) e última versão do Maven
    pares = {(n, p["version"]) for n, p in plugins_fork.items()}
    pares |= {(p["nome"], p["versao"]) for pr in projetos for m in pr["modulos"] for p in m["plugins"]}
    pares |= {(n, v) for ver in versoes for n, v in ver["plugins"].items()}
    with concurrent.futures.ThreadPoolExecutor(max_workers=12) as ex:
        fut_maven = ex.submit(ultimas_maven)
        infos = dict(zip(pares, ex.map(info_plugin, pares)))
        ultimas = fut_maven.result()

    def plugin_info(nome, versao):
        minimo, ultima = infos.get((nome, versao), ("", ""))
        g, art = nome.split(":")
        return {"plugin": art, "versao": versao, "maven_minimo": minimo, "ultima": ultima,
                "url": url_central(g, art, versao if versao and not versao.startswith("$") else ""),
                "url_ultima": url_central(g, art, ultima) if ultima else ""}

    lib_plugins = [plugin_info(n, p["version"]) for n, p in sorted(plugins_fork.items())]
    lib_minimo = max((p["maven_minimo"] for p in lib_plugins if p["maven_minimo"]), key=chave, default="")
    for pr in projetos:
        for m in pr["modulos"]:
            m["plugins"] = [dict(plugin_info(p["nome"], p["versao"]), origem=p["origem"]) for p in m["plugins"]]
            m["maven_minimo"] = max((p["maven_minimo"] for p in m["plugins"] if p["maven_minimo"]), key=chave, default="")
            if m["lib"]:
                m["lib"]["m2"] = jar_no_m2(m["lib"]["versao"])
            m["situacoes"] = avaliar_modulo(m, a.java_fork, mvn, versao_fork)

    ult3 = ultimas.get(mvn["versao"].split(".")[0]) if mvn["versao"] else ""
    sit_mvn = []
    if not mvn["versao"]:
        sit_mvn.append(("erro", "Maven (mvn) não encontrado no PATH"))
    else:
        if lib_minimo and chave(mvn["versao"]) < chave(lib_minimo):
            sit_mvn.append(("erro", f"A biblioteca exige Maven {lib_minimo}+ (plugins)"))
        if ult3 and chave(mvn["versao"]) < chave(ult3):
            sit_mvn.append(("aviso", f"Versão nova do Maven {mvn['versao'].split('.')[0]}: {ult3}"))
        if mvn["java_major"] and mvn["java_major"] < a.java_fork:
            sit_mvn.append(("erro", f"O Maven roda com Java {mvn['java']}, abaixo do Java {a.java_fork} da biblioteca"))
    if not any(c in ("erro", "aviso") for c, _ in sit_mvn):
        sit_mvn.insert(0, ("ok", "Em dia"))
    jar_fork = jar_no_m2(versao_fork)

    # Maven mínimo por versão e o que muda de uma para a outra
    for ver in versoes:
        mins = [(infos.get((n, v), ("", ""))[0], n.split(":")[1]) for n, v in ver["plugins"].items()]
        mins = [x for x in mins if x[0]]
        ver["maven_minimo"], ver["definido_por"] = max(mins, key=lambda x: chave(x[0])) if mins else ("", "")
        ver["atende"] = (not ver["maven_minimo"] or not mvn["versao"]
                         or chave(mvn["versao"]) >= chave(ver["maven_minimo"]))
        ver["plugins"] = [{"plugin": n.split(":")[1], "versao": v} for n, v in sorted(ver["plugins"].items())]
    conclusoes = []
    for antes, depois in zip(versoes, versoes[1:]):
        de, para = antes["tag"].lstrip("v"), depois["tag"].lstrip("v")
        proxima = depois["papel"].startswith("próxima")
        rotulo = f"Próxima atualização ({de} → {para})" if proxima else f"Branch anterior → atual ({de} → {para})"
        ma, md = antes["maven_minimo"] or "?", depois["maven_minimo"] or "?"
        if ma == md:
            texto = f"{rotulo}: o Maven mínimo não muda ({md})"
        else:
            texto = f"{rotulo}: o Maven mínimo muda de {ma} para {md} (por causa do {depois['definido_por']})"
        if antes["jdk_ci"] != depois["jdk_ci"]:
            texto += f"; a CI da {UPSTREAM} passa a compilar com JDK {depois['jdk_ci']} (era {antes['jdk_ci']})"
        if not depois["atende"]:
            cor_c = "erro"
            texto += (f". O Maven desta máquina ({mvn['versao']}) {'vai precisar' if proxima else 'precisa'} ser atualizado "
                      f"para {md} ou mais novo" + (f" (última: {ult3})" if ult3 else ""))
        else:
            cor_c = "aviso" if ma != md else "ok"
            texto += f". O Maven desta máquina ({mvn['versao'] or '?'}) atende" + (": não precisa atualizar" if proxima else "")
        conclusoes.append({"cor": cor_c, "texto": texto, "proxima": proxima,
                           "downloads": downloads_maven(ult3 or md) if not depois["atende"] else []})
    if versoes and not any(c["proxima"] for c in conclusoes):
        conclusoes.append({"cor": "ok", "proxima": True, "downloads": [], "texto": "Próxima atualização: a branch atual já está na última "
                           f"versão publicada pela {UPSTREAM}; não há mudança de Maven pendente"})

    pom_tag = ler_pom(git("show", f"{a.tag}:pom.xml")) if a.tag else None
    java_upstream = resolver(pom_tag["props"].get("java.version", ""), pom_tag["props"]) if pom_tag else ""
    dados = {"titulo": titulo, "java_fork": a.java_fork, "maven": mvn, "ultimas": ultimas,
             "artefato": ARTEFATO, "upstream": UPSTREAM, "java_upstream": java_upstream,
             "maven_situacoes": [{"cor": c, "texto": t} for c, t in sit_mvn],
             # Maven a baixar: a última da mesma linha, quando há versão nova ou alguma versão exige uma mais nova
             "maven_downloads": downloads_maven(ult3 or (ultimas and list(ultimas.values())[-1]) or "")
             if (not mvn["versao"] or any(c in ("erro", "aviso") for c, _ in sit_mvn)
                 or any(c["downloads"] for c in conclusoes)) and (ult3 or ultimas) else [],
             "biblioteca": {"versao": pom_fork["version"], "java": resolver(props_fork.get("java.version", ""), props_fork),
                            "plugins": lib_plugins, "maven_minimo": lib_minimo, "m2": jar_fork,
                            "comparacoes": comparacoes, "versoes": versoes, "conclusoes": conclusoes},
             "projetos": projetos}

    # ---- terminal
    cor = {"ok": VERDE, "aviso": AMARELO, "erro": VERMELHO, "info": ""}
    print()
    print(f"{AZUL}--- {titulo} ---{RESET}")
    print(f"  - Esta máquina: Maven {mvn['versao'] or '?'} (Java {mvn['java'] or '?'})"
          + (f" {CINZA}{mvn['home']}{RESET}" if mvn["home"] else "") + ".")
    if ultimas:
        print("    Últimas versões publicadas do Maven: " + ", ".join(f"{k}.x: {v}" for k, v in ultimas.items()) + ".")
    else:
        print(f"    {AMARELO}Não foi possível consultar o Maven Central (sem conexão?).{RESET}")
    for c, t in sit_mvn:
        print(f"    {cor[c]}{t}{RESET}")
    for d in dados["maven_downloads"][:1]:
        print(f"    {CINZA}Download ({d['rotulo']}): {d['url']}{RESET}")
    print(f"  - Biblioteca (fork {pom_fork['version']}, java.version {dados['biblioteca']['java']}): "
          f"Maven mínimo {lib_minimo or '?'}; plugins: "
          + ", ".join(f"{p['plugin']} {p['versao']}" + (f" (última {p['ultima']})" if p["ultima"] and chave(p["versao"]) < chave(p["ultima"]) else "")
                      for p in lib_plugins) + ".")
    if jar_fork:
        print(f"    {ARTEFATO}-{versao_fork}.jar no ~/.m2: compilado para Java {jar_fork['java'] or '?'} (instalado em {jar_fork['data']}).")
    else:
        print(f"    {AMARELO}{ARTEFATO}-{versao_fork}.jar ainda não está no ~/.m2 (rode 'mvn clean install' no fork).{RESET}")
    for v in versoes:
        print(f"    {v['tag'].lstrip('v')} ({v['papel']}): Maven mínimo {v['maven_minimo'] or '?'}"
              + (f" (definido pelo {v['definido_por']})" if v["definido_por"] else "")
              + (f", CI da {UPSTREAM} com JDK {v['jdk_ci']}" if v["jdk_ci"] else "") + ".")
    for c in conclusoes:
        print(f"    {cor[c['cor']]}{c['texto']}.{RESET}")
    for c in comparacoes:
        mud = ", ".join(f"{p['plugin']} {p['antes'] or '—'} → {p['depois'] or '—'}" for p in c["plugins"]) or "nenhuma"
        print(f"    Plugins {c['de'].lstrip('v')} → {c['para'].lstrip('v')}: {mud}.")
    if not projetos:
        print(f"  - Nenhum projeto que use a biblioteca {ARTEFATO} foi encontrado.")
    for pr in projetos:
        print()
        print(f"  - Projeto {pr['nome']} ({pr['branch'] or 'sem git'})"
              + (f", Maven Wrapper {pr['wrapper']}" if pr["wrapper"] else "") + ":")
        for m in pr["modulos"]:
            if m["packaging"] == "pom" and not m["lib"] and len(pr["modulos"]) > 1:
                continue
            cores = [s["cor"] for s in m["situacoes"]]
            c = VERMELHO if "erro" in cores else AMARELO if "aviso" in cores else VERDE
            lib = f", {ARTEFATO} {m['lib']['versao']}" if m["lib"] else ""
            pai = f", parent {m['parent']}" if m["parent"] else ""
            print(f"      {c}{m['modulo']} [{m['packaging']}]: Java {m['java'] or '?'}{lib}{RESET}{CINZA}{pai}{RESET}")
            for s in m["situacoes"]:
                if s["cor"] != "ok":
                    print(f"          {s['texto']}")
            for d in m["downloads"][:1]:
                print(f"          {CINZA}Download ({d['rotulo']}): {d['url']}{RESET}")

    if a.json:
        with open(a.json, "w", encoding="utf-8") as f:
            json.dump(dados, f, ensure_ascii=False)
    return 0


if __name__ == "__main__":
    sys.exit(main())
