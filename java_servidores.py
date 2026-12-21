#!/usr/bin/env python3
"""Versões do Java: biblioteca, esta máquina, últimas publicadas e servidores.

Compartilhado pelo aplicar_patches_git_nfe.sh e pelo aplicar_patches_git_nfse.sh (show_java_servidores),
chamado na raiz do fork, com:
  --artefato A         artifactId da biblioteca (nfe, nfse)
  --jar-regex R        nome dos jars da biblioteca nas aplicações (padrão: A-<versão>.jar)
  --java-fork N        Java para o qual o fork compila (LOCAL_JAVA_VERSION): mínimo nos servidores
  --tag vX.Y.Z         versão da branch atual (para ler o java.version do upstream nela)
  --tag-anterior vX    versão anterior (para dizer se o upstream mudou o java.version)
  --servidor DIR       raiz do disco C: de um servidor Windows (pasta de rede montada); repetível
  --json SAIDA         dados estruturados para o relatório HTML (opcional)

Em cada servidor (pasta montada, ex.: /Volumes/186.250.136.212 no macOS ou //186.250.136.212/c$
no Git Bash), sem executar nada nele:
  - JDKs/JREs instalados em Program Files\\Java (e Corretto, Adoptium, Zulu...), pela versão do
    arquivo "release" ou pelo nome da pasta;
  - Java usado de fato por cada Tomcat (último log de inicialização: "Java Home"/"JVM Version") e
    por cada GlassFish (AS_JAVA do asenv.bat), e as aplicações com a biblioteca em cada um.
Compara o Java em uso com o mínimo da biblioteca, com o Java desta máquina e com a última versão
publicada do Amazon Corretto da mesma versão principal (GitHub; sem conexão, só não compara).
"""
import argparse
import json
import os
import platform
import re
import subprocess
import sys
import urllib.request

AZUL, VERDE, AMARELO, VERMELHO, CINZA, RESET = ("\033[0;34m", "\033[0;32m", "\033[1;33m",
                                                "\033[0;31m", "\033[0;90m", "\033[0m")
MAJORS_CORRETTO = (8, 11, 17, 21, 25)
PASTAS_JAVA = ["Program Files/Java", "Program Files/Java/Corretto", "Program Files/Java/latest",
               "Program Files (x86)/Java", "Program Files/Amazon Corretto", "Program Files/Eclipse Adoptium",
               "Program Files/Zulu", "Program Files/Microsoft", "Program Files/BellSoft"]


# ------------------------------------------------------------------ versões
def versao_java(txt):
    """'1.8.0_171' / '21.0.11+10-LTS' / 'jdk1.7.0_79' / 'jdk21.0.7_6' -> (major, (tupla p/ comparar), 'texto')."""
    m = re.search(r"1\.(\d+)\.0_(\d+)", txt)
    if m:
        major, upd = int(m.group(1)), int(m.group(2))
        return major, (major, 0, upd), f"1.{major}.0_{upd}"
    m = re.search(r"(?<![\d.])(\d{2})(?:\.(\d+))?(?:\.(\d+))?", txt)
    if m and 9 <= int(m.group(1)) <= 40:
        nums = tuple(int(x or 0) for x in m.groups())
        return nums[0], nums, ".".join(str(n) for n in nums)
    return None


def ler_release(home):
    try:
        with open(os.path.join(home, "release"), encoding="utf-8", errors="replace") as f:
            txt = f.read()
    except OSError:
        return None, ""
    v = re.search(r'JAVA_VERSION="([^"]+)"', txt)
    fornecedor = re.search(r'IMPLEMENTOR="([^"]+)"', txt)
    return (versao_java(v.group(1)) if v else None), (fornecedor.group(1) if fornecedor else "")


def versao_da_pasta(home):
    v, fornecedor = ler_release(home)
    return (v or versao_java(os.path.basename(home.rstrip("/")))), fornecedor


def git(*args):
    try:
        return subprocess.run(["git", *args], capture_output=True, check=True).stdout.decode("utf-8", "replace")
    except (OSError, subprocess.CalledProcessError):
        return ""


def java_version_pom(tag):
    m = re.search(r"<java\.version>\s*([^<\s]+)\s*</java\.version>", git("show", f"{tag}:pom.xml"))
    return m.group(1) if m else ""


# ------------------------------------------------------------------ esta máquina
def javas_locais():
    """[{'versao','major','tupla','fornecedor','caminho','padrao'}] desta máquina."""
    locais = []
    padrao = None
    try:
        saida = subprocess.run(["java", "-version"], capture_output=True, text=True).stderr
        v = versao_java(re.search(r'version "([^"]+)"', saida).group(1))
        if v:
            padrao = v
    except (OSError, AttributeError):
        pass
    if platform.system() == "Darwin":
        try:
            saida = subprocess.run(["/usr/libexec/java_home", "-V"], capture_output=True, text=True).stderr
        except OSError:
            saida = ""
        for linha in saida.splitlines():
            m = re.match(r'\s+(\S+)\s+\(([^)]*)\)\s+"([^"]*)"\s+-\s+"[^"]*"\s+(\S.*)$', linha)
            if not m or "Internet Plug-Ins" in m.group(4):
                continue
            v = versao_java(m.group(1))
            if v:
                locais.append({"versao": v[2], "major": v[0], "tupla": v[1], "fornecedor": m.group(3),
                               "caminho": m.group(4).strip(), "padrao": padrao is not None and v[1] == padrao[1]})
    if not locais and padrao:
        locais.append({"versao": padrao[2], "major": padrao[0], "tupla": padrao[1], "fornecedor": "",
                       "caminho": os.environ.get("JAVA_HOME", "java (PATH)"), "padrao": True})
    return locais, padrao


# ------------------------------------------------------------------ últimas publicadas
def corretto_pelo_download(major):
    """Alternativa à API do GitHub (limitada a 60 consultas/hora): o link "latest" do Corretto redireciona
    para o arquivo da versão (…/resources/21.0.13.1.2/…), de onde sai a tag. Sem a data de publicação."""
    try:
        req = urllib.request.Request(f"https://corretto.aws/downloads/latest/amazon-corretto-{major}-x64-windows-jdk.msi",
                                     method="HEAD", headers={"User-Agent": "aplicar_patches_git"})
        with urllib.request.urlopen(req, timeout=15) as r:
            m = re.search(r"/resources/([\d.]+)/", r.geturl())
    except (OSError, ValueError):
        return None
    return {"tag_name": m.group(1), "published_at": ""} if m else None


def ultimas_corretto():
    """{major: (tupla, 'texto', 'data')} da última versão do Amazon Corretto (GitHub, sem login)."""
    ultimas = {}
    for major in MAJORS_CORRETTO:
        try:
            req = urllib.request.Request(f"https://api.github.com/repos/corretto/corretto-{major}/releases/latest",
                                         headers={"Accept": "application/vnd.github+json",
                                                  "User-Agent": "aplicar_patches_git"})
            with urllib.request.urlopen(req, timeout=15) as r:
                dados = json.load(r)
        except (OSError, ValueError):
            dados = corretto_pelo_download(major)   # GitHub fora ou no limite de consultas
            if not dados:
                continue
        tag = dados.get("tag_name", "")
        p = tag.split(".")
        if major == 8 and len(p) > 1:            # "8.514.01.1" -> 1.8.0_514
            v = versao_java(f"1.8.0_{int(p[1])}")
        else:                                     # "21.0.13.1.2" -> 21.0.13
            v = versao_java(".".join(p[:3]))
        if v:
            ultimas[major] = (v[1], v[2], dados.get("published_at", "")[:10], tag)
    return ultimas


def plataforma_local():
    """Sufixo do instalador do Corretto para esta máquina: 'aarch64-macos-jdk.pkg', 'x64-windows-jdk.msi'..."""
    sistema, maq = platform.system(), platform.machine().lower()
    arq = "aarch64" if maq in ("arm64", "aarch64") else "x64"
    if sistema == "Darwin":
        return f"{arq}-macos-jdk.pkg", f"macOS {'Apple Silicon' if arq == 'aarch64' else 'Intel'} (.pkg)"
    if sistema == "Linux":
        return f"{arq}-linux-jdk.tar.gz", f"Linux {arq} (.tar.gz)"
    return "x64-windows-jdk.msi", "Windows x64 (.msi)"


def downloads_corretto(major, ultimas, local=False):
    """Links do instalador (sempre a última versão da linha) e da página da versão no GitHub.
    Servidores: Windows x64 (.msi); esta máquina: o instalador do sistema dela."""
    sufixo, rotulo = plataforma_local() if local else ("x64-windows-jdk.msi", "Windows x64 (.msi)")
    ult = ultimas.get(major)
    links = [{"rotulo": f"Corretto {major} {ult[1] if ult else ''} {rotulo}".replace("  ", " "),
              "url": f"https://corretto.aws/downloads/latest/amazon-corretto-{major}-{sufixo}"}]
    links.append({"rotulo": f"Página da versão (todos os instaladores)",
                  "url": f"https://github.com/corretto/corretto-{major}/releases" + (f"/tag/{ult[3]}" if ult else "")})
    return links


def downloads_do_uso(uso, java_fork, locais, ultimas):
    """Corretto a instalar no serviço: o mínimo da biblioteca, se abaixo dele; senão a última da mesma linha."""
    if not uso["major"]:
        return []
    if uso["major"] < java_fork:
        return downloads_corretto(java_fork, ultimas)
    ultima = ultimas.get(uso["major"])
    mais_novo_local = any(l["major"] == uso["major"] and tuple(l["tupla"]) > tuple(uso["tupla"]) for l in locais)
    if (ultima and tuple(uso["tupla"]) < tuple(ultima[0])) or mais_novo_local:
        return downloads_corretto(uso["major"], ultimas)
    return []


# ------------------------------------------------------------------ servidores
def caminho_no_servidor(raiz, caminho_windows):
    """'C:\\Program Files\\Java\\jdk1.8.0_171' -> '<raiz>/Program Files/Java/jdk1.8.0_171' (disco C:)."""
    c = caminho_windows.strip().strip('"').replace("\\", "/")
    c = re.sub(r"^[A-Za-z]:/?", "", c)
    return os.path.join(raiz, c)


def instalados(raiz):
    achados, vistos, versoes = [], set(), set()
    for pasta in PASTAS_JAVA:
        base = os.path.join(raiz, pasta)
        try:
            nomes = sorted(os.listdir(base))
        except OSError:
            continue
        for nome in nomes:
            home = os.path.join(base, nome)
            if home in vistos or not os.path.isdir(os.path.join(home, "bin")):
                continue
            vistos.add(home)
            v, fornecedor = versao_da_pasta(home)
            if v and (v[2], fornecedor) not in versoes:   # ex.: Java\latest\jre-1.8 = Java\jre1.8.0_451
                versoes.add((v[2], fornecedor))
                achados.append({"versao": v[2], "major": v[0], "tupla": v[1], "fornecedor": fornecedor,
                                "pasta": os.path.relpath(home, raiz)})
    return achados


# Biblioteca procurada nas aplicações: definida em main() por --artefato/--jar-regex
ARTEFATO, JAR_REGEX = "nfe", r"(nfe|NfeCore)-[\d.]+.*\.jar$"


def jars_lib(pasta_lib):
    try:
        return sorted(n for n in os.listdir(pasta_lib) if re.match(JAR_REGEX, n))
    except OSError:
        return []


def apps_tomcat(raiz, tomcat):
    apps = []
    try:
        nomes = sorted(os.listdir(os.path.join(tomcat, "webapps")))
    except OSError:
        nomes = []
    for nome in nomes:
        jars = jars_lib(os.path.join(tomcat, "webapps", nome, "WEB-INF", "lib"))
        if jars:
            apps.append({"app": nome, "jars": jars})
    try:
        with open(os.path.join(tomcat, "conf", "server.xml"), encoding="utf-8", errors="replace") as f:
            server_xml = re.sub(r"(?s)<!--.*?-->", "", f.read())
    except OSError:
        server_xml = ""
    for doc in re.findall(r'docBase="([A-Za-z]:[^"]+)"', server_xml):
        jars = jars_lib(os.path.join(caminho_no_servidor(raiz, doc), "WEB-INF", "lib"))
        if jars:
            apps.append({"app": doc, "jars": jars})
    return apps


def java_do_tomcat(tomcat):
    """(java_home, versão, data do log) do último log de inicialização do Tomcat."""
    logs = os.path.join(tomcat, "logs")
    try:
        nomes = sorted((n for n in os.listdir(logs) if n.startswith("catalina") and n.endswith(".log")),
                       reverse=True)
    except OSError:
        return "", None, ""
    for nome in nomes[:60]:
        try:
            with open(os.path.join(logs, nome), encoding="utf-8", errors="replace") as f:
                txt = f.read()
        except OSError:
            continue
        homes = re.findall(r"Java Home:\s*(.+)", txt)
        jvms = re.findall(r"JVM Version:\s*(\S+)", txt)
        if homes or jvms:
            data = re.search(r"(\d{4}-\d{2}-\d{2})", nome)
            return (homes[-1].strip() if homes else "", versao_java(jvms[-1]) if jvms else None,
                    data.group(1) if data else "")
    return "", None, ""


def em_uso(raiz):
    usos = []
    # Tomcat (serviço do Windows): o Java vem do log de inicialização
    base = os.path.join(raiz, "Program Files", "Apache Software Foundation")
    try:
        tomcats = sorted(os.listdir(base))
    except OSError:
        tomcats = []
    for nome in tomcats:
        tomcat = os.path.join(base, nome)
        if not os.path.isfile(os.path.join(tomcat, "conf", "server.xml")):
            continue
        if nome.startswith("_") or nome.endswith("_"):
            continue   # cópias de segurança ("Tomcat 9.0_", "_Tomcat 6.0"), sem serviço
        home, v, data = java_do_tomcat(tomcat)
        fonte = f"log de inicialização de {data}" if data else ""
        if not home and not v:
            # Tomcat 6 não registra o Java no log: tenta o setenv.bat
            try:
                with open(os.path.join(tomcat, "bin", "setenv.bat"), encoding="utf-8", errors="replace") as f:
                    m = re.search(r"(?im)^\s*set\s+\"?(?:JAVA_HOME|JRE_HOME)=([^\"\r\n]+)", f.read())
                home, fonte = (m.group(1).strip(), "setenv.bat") if m else ("", "")
            except OSError:
                pass
        if home and not v:
            v = versao_da_pasta(caminho_no_servidor(raiz, home))[0]
        usos.append({"servico": f"Tomcat ({nome})", "java_home": home, "versao": v[2] if v else "",
                     "major": v[0] if v else None, "tupla": v[1] if v else None,
                     "fonte": fonte or "o log não informa o Java: veja na aba Java do bin\\tomcat*w.exe do servidor",
                     "apps": apps_tomcat(raiz, tomcat)})
    # GlassFish: AS_JAVA do asenv.bat
    for pasta in ("Program Files", "Program Files/Java"):
        try:
            nomes = sorted(os.listdir(os.path.join(raiz, pasta)))
        except OSError:
            continue
        for nome in nomes:
            gf = os.path.join(raiz, pasta, nome, "glassfish")
            asenv = os.path.join(gf, "config", "asenv.bat")
            if not nome.lower().startswith(("glassfish", "payara")) or not os.path.isfile(asenv):
                continue
            with open(asenv, encoding="utf-8", errors="replace") as f:
                m = re.search(r"(?im)^\s*set\s+AS_JAVA=(.+)$", f.read())
            home = m.group(1).strip() if m else ""
            v = versao_da_pasta(caminho_no_servidor(raiz, home))[0] if home else None
            apps = []
            dominios = os.path.join(gf, "domains")
            try:
                for dom in sorted(os.listdir(dominios)):
                    pasta_apps = os.path.join(dominios, dom, "applications")
                    if not os.path.isdir(pasta_apps):
                        continue
                    for app in sorted(os.listdir(pasta_apps)):
                        jars = jars_lib(os.path.join(pasta_apps, app, "WEB-INF", "lib"))
                        if jars:
                            apps.append({"app": f"{dom}/{app}", "jars": jars})
            except OSError:
                pass
            usos.append({"servico": f"GlassFish ({os.path.join(pasta, nome)})", "java_home": home,
                         "versao": v[2] if v else "", "major": v[0] if v else None, "tupla": v[1] if v else None,
                         "fonte": "AS_JAVA do asenv.bat" if home else "AS_JAVA não definido (usa o Java do PATH)",
                         "apps": apps})
    return usos


def avaliar(uso, java_fork, locais, padrao, ultimas):
    """Situações [(cor, texto)] do Java em uso por um serviço."""
    sit = []
    if not uso["major"]:
        return [("aviso", "Não foi possível identificar o Java em uso")]
    usa_lib = any(j.startswith(f"{ARTEFATO}-") for a in uso["apps"] for j in a["jars"])
    if uso["major"] < java_fork:
        sit.append(("erro" if usa_lib else "aviso",
                    f"Precisa atualizar: a biblioteca exige Java {java_fork} ou mais novo"
                    + ("" if usa_lib else f" (nenhuma aplicação com a biblioteca {ARTEFATO} neste serviço)")))
    ultima = ultimas.get(uso["major"])
    if ultima and tuple(uso["tupla"]) < tuple(ultima[0]):
        sit.append(("aviso", f"Atualização disponível: {uso['versao']} → {ultima[1]} (Corretto" + (f", {ultima[2]})" if ultima[2] else ")")))
    mesmo = [l for l in locais if l["major"] == uso["major"]]
    if mesmo:
        maior = max(mesmo, key=lambda l: tuple(l["tupla"]))
        if tuple(maior["tupla"]) > tuple(uso["tupla"]):
            sit.append(("aviso", f"Mais antigo que o desta máquina ({maior['versao']})"))
        elif tuple(maior["tupla"]) < tuple(uso["tupla"]):
            sit.append(("info", f"Mais novo que o desta máquina ({maior['versao']})"))
    if padrao and padrao[0] > uso["major"] and uso["apps"]:
        sit.append(("info", f"Esta máquina compila com Java {padrao[0]}: os projetos publicados aqui precisam "
                            f"gerar bytecode para Java {uso['major']} ou anterior (release/target)"))
    if not any(c in ("erro", "aviso") for c, _ in sit):
        sit.insert(0, ("ok", "Em dia"))
    return sit


# ------------------------------------------------------------------ saída
def main():
    global ARTEFATO, JAR_REGEX
    ap = argparse.ArgumentParser()
    ap.add_argument("--java-fork", type=int, default=8)
    ap.add_argument("--tag", default="")
    ap.add_argument("--tag-anterior", default="")
    ap.add_argument("--servidor", action="append", default=[])
    ap.add_argument("--artefato", default=ARTEFATO)
    ap.add_argument("--jar-regex", default="")
    ap.add_argument("--json", default="")
    a = ap.parse_args()
    ARTEFATO = a.artefato
    JAR_REGEX = a.jar_regex or (JAR_REGEX if a.artefato == "nfe" else rf"{re.escape(a.artefato)}-[\d.]+.*\.jar$")

    locais, padrao = javas_locais()
    ultimas = ultimas_corretto()
    up_atual, up_ant = java_version_pom(a.tag) if a.tag else "", java_version_pom(a.tag_anterior) if a.tag_anterior else ""
    titulo = "Versões do Java: biblioteca, esta máquina e servidores"
    dados = {"titulo": titulo, "java_fork": a.java_fork, "tag": a.tag, "tag_anterior": a.tag_anterior,
             "upstream_atual": up_atual, "upstream_anterior": up_ant,
             "locais": locais, "padrao": padrao[2] if padrao else "",
             "ultimas": {str(k): {"versao": v[1], "data": v[2], "tag": v[3],
                                  "downloads": downloads_corretto(k, ultimas, local=True)} for k, v in sorted(ultimas.items())},
             "servidores": []}

    print()
    print(f"{AZUL}--- {titulo} ---{RESET}")
    txt_up = f"java.version do upstream na {a.tag.lstrip('v')}: {up_atual or '?'}"
    if up_ant and up_ant != up_atual:
        txt_up += f" ({AMARELO}mudou: era {up_ant} na {a.tag_anterior.lstrip('v')}{RESET})"
    elif up_ant:
        txt_up += f" (igual ao da {a.tag_anterior.lstrip('v')})"
    print(f"  - Biblioteca: o fork compila para Java {a.java_fork} (LOCAL_JAVA_VERSION), então os servidores "
          f"precisam de Java {a.java_fork} ou mais novo. {txt_up}.")
    for l in locais:   # JDKs desta máquina com versão mais nova publicada: link do instalador
        ult = ultimas.get(l["major"])
        l["downloads"] = downloads_corretto(l["major"], ultimas, local=True) \
            if ult and tuple(l["tupla"]) < tuple(ult[0]) else []
    print(f"  - Esta máquina: Java {padrao[2] if padrao else '?'} (padrão)"
          + (f"; instalados: {', '.join(l['versao'] for l in locais)}" if len(locais) > 1 else "") + ".")
    if ultimas:
        print("  - Últimas versões do Amazon Corretto: "
              + ", ".join(f"{k}: {v[1]}" + (f" ({v[2][8:10]}/{v[2][5:7]}/{v[2][:4]})" if v[2] else "") for k, v in sorted(ultimas.items())) + ".")
    else:
        print(f"  - {AMARELO}Não foi possível consultar as últimas versões do Corretto (sem conexão?).{RESET}")
    for l in locais:
        if l["downloads"]:
            print(f"    {AMARELO}Java {l['versao']} desta máquina → {ultimas[l['major']][1]}{RESET}: download {l['downloads'][0]['url']}")

    for raiz in a.servidor:
        nome = os.path.basename(raiz.rstrip("/")) or raiz
        srv = {"nome": nome, "raiz": raiz, "acessivel": os.path.isdir(raiz), "instalados": [], "em_uso": []}
        dados["servidores"].append(srv)
        print()
        if not srv["acessivel"]:
            print(f"  - {AMARELO}Servidor {nome}: pasta {raiz} não está acessível (servidor não montado?).{RESET}")
            continue
        srv["instalados"] = instalados(raiz)
        srv["em_uso"] = em_uso(raiz)
        for uso in srv["em_uso"]:
            uso["situacoes"] = [{"cor": c, "texto": t} for c, t in avaliar(uso, a.java_fork, locais, padrao, ultimas)]
            uso["downloads"] = downloads_do_uso(uso, a.java_fork, locais, ultimas)
        print(f"  - Servidor {nome}: instalados {', '.join(i['versao'] for i in srv['instalados']) or 'nenhum encontrado'}.")
        for uso in srv["em_uso"]:
            cores = [s["cor"] for s in uso["situacoes"]]
            cor = VERMELHO if "erro" in cores else AMARELO if "aviso" in cores else VERDE
            apps = "; ".join(f"{x['app']} ({', '.join(x['jars'])})" for x in uso["apps"])
            print(f"      {cor}{uso['servico']}: Java {uso['versao'] or '?'}{RESET} {CINZA}({uso['fonte']}){RESET}")
            for s in uso["situacoes"]:
                print(f"          {s['texto']}")
            for d in uso["downloads"][:1]:
                print(f"          {CINZA}Download ({d['rotulo']}): {d['url']}{RESET}")
            if apps:
                print(f"          {CINZA}Com a biblioteca: {apps}{RESET}")
    print(f"    {CINZA}Java em uso: Tomcat pelo último log de inicialização (se o serviço foi trocado de Java depois,"
          f" vale o novo); GlassFish pelo AS_JAVA do asenv.bat.{RESET}")

    if a.json:
        with open(a.json, "w", encoding="utf-8") as f:
            json.dump(dados, f, ensure_ascii=False)
    return 0


if __name__ == "__main__":
    sys.exit(main())
