#!/usr/bin/env python3
"""Layouts de DANFE NF-e (JasperReports) dos projetos x Notas Técnicas que mudam o DANFE.

Chamado pelo aplicar_patches_git_nfe.sh (show_danfe_layouts), nos dois modos, com:
  --base DIR           pasta onde procurar os projetos (PROJETOS_BASE_DIR)
  --nt-url URL         página de Notas Técnicas do Portal Nacional da NF-e
  --meses N            NTs publicadas nos últimos N meses (NT_MESES)
  --json SAIDA         dados estruturados para o relatório HTML (opcional)

ou, para alterar os layouts de um projeto (só depois do "S" do usuário, na branch nova do projeto):
  --aplicar DIR        troca danfe e danfe_itens (.jrxml e .jasper) de DIR pelos de danfe_modelo_nfe/

Sem --aplicar, só lê arquivos: nenhum .jrxml ou .jasper é alterado. Com --aplicar, só troca quando é seguro
(ver motivo_manual): layout atual idêntico a uma versão conhecida (MODELOS_CONHECIDOS), sem alteração
pendente no git e projeto com a mesma versão do JasperReports do modelo. Senão, não altera e diz o motivo.
  - Procura danfe*.jrxml e danfe*.jasper na pasta src/ de cada projeto (ignora target e cópias fora de src/).
  - Compara os campos (fieldDescription) de cada .jrxml com os exigidos por NT (REGRAS, abaixo). Campo
    declarado mas não usado em nenhuma expressão conta como falta: não sai impresso.
  - Compara o .jasper com o .jrxml: campo que só existe no .jrxml = .jasper desatualizado (recompilar);
    só textos fixos diferentes = conferir antes (o erro pode estar no .jrxml, ex.: acento corrompido).
  - Lista as NTs de DANFE do portal. NT ou versão que ainda não está em REGRAS aparece como "mapear campos".

NT NOVA (ou versão nova): leia o PDF e inclua ou atualize a entrada em REGRAS, inclusive "versao"; depois
atualize os arquivos de danfe_modelo_nfe/ (jrxml e jasper compilado no Java 8 com o JasperReports de
JASPER_MODELO) e inclua em MODELOS_CONHECIDOS o md5 dos jrxml novos e dos que eles substituem. As regras
não são extraídas do PDF automaticamente. NT que muda o DANFE sem citar "DANFE" no assunto do portal não é
detectada.
"""
import argparse
import datetime
import hashlib
import html
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import urllib.parse
import xml.etree.ElementTree as ET

AZUL, VERDE, AMARELO, VERMELHO, CINZA, RESET = ("\033[0;34m", "\033[0;32m", "\033[1;33m",
                                                "\033[0;31m", "\033[0;90m", "\033[0m")
TITULO = "Layouts do DANFE NF-e (jrxml/jasper) e Notas Técnicas"

# Campos por NT. Cada campo: (tipo, item da NT, nome impresso, caminhos aceitos no XML).
#   obrigatorio  deve estar no layout
#   condicional  impresso só quando informado no XML, mas o layout precisa prever
#   facultativo  a NT deixa opcional ou depende de definição futura
# Caminho: os trechos precisam aparecer nessa ordem no fieldDescription, e o último ser a tag final
# ("gIBSUF/pAliqEfet" aceita "imposto/IBSCBS/gIBSCBS/gIBSUF/gRed/pAliqEfet").
# "conferir": (arquivo, item, caminho, aviso) exibido quando o layout imprime aquele campo; são regras
# de cálculo, que a presença do campo não resolve. O layout do modelo já faz esse cálculo.
REGRAS = [{
    "numero": "2026.010", "versao": (1, 10), "titulo": "DANFE Reforma Tributária (modelo 55)",
    "prazo": "Até 01/2027 (produção)",   # texto da tabela de cronograma da NT
    "campos": {
        "danfe": [
            ("obrigatorio", "4.1", "Valor da CBS", ["IBSCBSTot/gCBS/vCBS"]),
            ("obrigatorio", "4.1", "Valor do IBS UF", ["IBSCBSTot/gIBSUF/vIBSUF"]),
            ("obrigatorio", "4.1", "Valor do IBS Município", ["IBSCBSTot/gIBSMun/vIBSMun"]),
            ("obrigatorio", "4.1", "Valor do Imposto Seletivo", ["ISTot/vIS"]),
            ("condicional", "4.1", "Valor do IBS Monofásico", ["IBSCBSTot/vIBSMono"]),
            ("condicional", "4.1", "Valor da CBS Monofásica", ["IBSCBSTot/vCBSMono"]),
            ("condicional", "4.1", "Valor do IBS Monofásico por Retenção", ["IBSCBSTot/vIBSMonoReten"]),
            ("condicional", "4.1", "Valor da CBS Monofásica por Retenção", ["IBSCBSTot/vCBSMonoReten"]),
            ("obrigatorio", "4.2", "Código do Regime Tributário", ["emit/CRT"]),
            ("condicional", "4.6", "Valor do FCP", ["ICMSTot/vFCP"]),
            ("condicional", "4.6", "Valor do FCP retido por ST", ["ICMSTot/vFCPST"]),
            ("condicional", "4.6", "Valor do DIFAL na UF de destino", ["ICMSTot/vICMSUFDest"]),
            ("condicional", "4.6", "Valor do FCP na UF de destino", ["ICMSTot/vFCPUFDest"]),
            ("condicional", "4.6", "BC do ICMS monofásico", ["ICMSTot/qBCMono"]),
            ("condicional", "4.6", "Valor do ICMS monofásico", ["ICMSTot/vICMSMono"]),
            ("condicional", "4.6", "BC do ICMS monofásico por retenção", ["ICMSTot/qBCMonoReten"]),
            ("condicional", "4.6", "Valor do ICMS monofásico por retenção", ["ICMSTot/vICMSMonoReten"]),
            ("condicional", "4.11", "Valor total da nota (vNFTot, quando informado)", ["total/vNFTot"]),
            ("facultativo", "4.7", "QR Code (condições de uso dependem de NT futura)", ["infNFeSupl/qrCode"]),
        ],
        "danfe_itens": [
            ("obrigatorio", "4.3", "Classificação Tributária do IBS/CBS", ["IBSCBS/cClassTrib"]),
            ("obrigatorio", "4.3", "Base de Cálculo IBS/CBS", ["gIBSCBS/vBC"]),
            ("obrigatorio", "4.3", "Alíquota IBS UF", ["gIBSCBS/gIBSUF/pIBSUF"]),
            ("obrigatorio", "4.3", "Alíquota efetiva IBS UF (com redução)", ["gIBSCBS/gIBSUF/pAliqEfet"]),
            ("obrigatorio", "4.3", "Valor IBS UF", ["gIBSCBS/gIBSUF/vIBSUF"]),
            ("obrigatorio", "4.3", "Alíquota IBS Município", ["gIBSCBS/gIBSMun/pIBSMun"]),
            ("obrigatorio", "4.3", "Alíquota efetiva IBS Município (com redução)", ["gIBSCBS/gIBSMun/pAliqEfet"]),
            ("obrigatorio", "4.3", "Valor IBS Município", ["gIBSCBS/gIBSMun/vIBSMun"]),
            ("obrigatorio", "4.3", "Alíquota CBS", ["gIBSCBS/gCBS/pCBS"]),
            ("obrigatorio", "4.3", "Alíquota efetiva CBS (com redução)", ["gIBSCBS/gCBS/pAliqEfet"]),
            ("obrigatorio", "4.3", "Valor CBS", ["gIBSCBS/gCBS/vCBS"]),
            ("obrigatorio", "4.3", "Base de Cálculo do IS", ["IS/vBCIS"]),
            ("obrigatorio", "4.3", "Alíquota do IS", ["IS/pIS"]),
            ("obrigatorio", "4.3", "Valor do IS", ["IS/vIS"]),
            ("condicional", "4.4", "Monofásico: base em quantidade (Ad Rem)", ["gIBSCBSMono/qBCMono"]),
            ("condicional", "4.4", "Monofásico: alíquota Ad Rem do IBS", ["gIBSCBSMono/adRemIBS"]),
            ("condicional", "4.4", "Monofásico: alíquota Ad Rem da CBS", ["gIBSCBSMono/adRemCBS"]),
            ("condicional", "4.4", "Monofásico: base em valor (Ad Valorem)", ["gIBSCBSMono/vBCMono"]),
            ("condicional", "4.4", "Monofásico: alíquota Ad Valorem do IBS UF", ["gIBSCBSMono/pAliqMonoUF"]),
            ("condicional", "4.4", "Monofásico: alíquota Ad Valorem do IBS Município", ["gIBSCBSMono/pAliqMonoMun"]),
            ("condicional", "4.4", "Monofásico: alíquota Ad Valorem da CBS", ["gIBSCBSMono/pAliqMonoCBS"]),
            ("condicional", "4.4", "Monofásico: valor do IBS", ["gIBSCBSMono/vIBSMono"]),
            ("condicional", "4.4", "Monofásico: valor da CBS", ["gIBSCBSMono/vCBSMono"]),
            # A tag era pISEspec nos schemas antigos; no pacote atual (PL_010h) é adRemIS
            ("condicional", "4.5", "IS por unidade: alíquota específica", ["IS/adRemIS", "IS/pISEspec"]),
            ("condicional", "4.5", "IS por unidade: unidade tributável", ["IS/uTrib"]),
            ("condicional", "4.5", "IS por unidade: quantidade tributável", ["IS/qTrib"]),
        ],
        "danfe_fatura": [],   # a NT não traz campo novo para a fatura
    },
    "conferir": [
        ("danfe_itens", "4.8", "prod/vUnCom",
         "VLR UNIT imprime vUnCom; a NT pede o preço comercial já com IBS, CBS e IS"),
        ("danfe_itens", "4.9", "prod/vProd",
         "VLR TOTAL imprime vProd; a NT pede qCom x preço unitário comercial"),
        ("danfe", "4.10", "ICMSTot/vFrete",
         "frete, seguro, desconto e outras despesas vêm do XML; a NT pede os valores comerciais"),
        ("danfe", "4.11", "ICMSTot/vProd",
         "VALOR TOTAL DOS PRODUTOS imprime vProd; a NT pede a soma dos totais comerciais dos itens"),
        ("danfe", "4.11", "ICMSTot/vNF",
         "VALOR TOTAL DA NOTA: sem vNFTot no XML sai o vNF; a NT pede o valor final cobrado"),
    ],
}]

# Modelo aplicado nos projetos (--aplicar) e versão do JasperReports com que foi compilado e testado
MODELO_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "danfe_modelo_nfe")
JASPER_MODELO = "4.0.0"
# md5 dos .jrxml que o modelo substitui sem perder campo nem parâmetro. Layout com outro md5 foi
# personalizado: não é trocado automaticamente.
MODELOS_CONHECIDOS = {
    "danfe": {"b567bd673cf1fd6e7ff37be9f091772b",         # layout antigo (web-service-nfe, bwWeb-git)
              "4f48333460a89f9a6cb557437f4a8088",         # o mesmo, com acentos corrompidos (bwWeb_aws-cat-git)
              "2518a373261624b8eff5598631caaa72",         # NT 2026.010, novembro/2026 (bwWeb_aws-git)
              "da520517ea26b3ea0c4f56134bc98439",         # NT 2026.010, dezembro/2026 (ipack-git)
              "264c3641fe14cc15f58f184284063077",         # 28/12/2026, antes dos quadros da página 11 da NT
              "f76c039106df02402fd075c0f11a6d54",         # 29/12/2026, antes do preço com IBS/CBS/IS
              "92b5f90e9c304233d97e6052a1c94778",         # 29/12/2026, títulos dos quadros com fundo cinza
              "be85594b578d8be4c5268cd4d0d3552f",         # 31/12/2026, quadros da página 11 sem o preço com IBS/CBS/IS
              "2bf3256a7185bb3473e36a7194473f8a"},        # modelo atual
    "danfe_itens": {"9c5141fbfe3a5cf790b2a5af076889e6",   # layout antigo (bwWeb-git)
                    "7b2230bc936d8a821bf7914a5adb2f0b",   # o mesmo, com acentos corrompidos (bwWeb_aws-cat-git)
                    "78a9524387154f3f392ccbdedcb50eca",   # layout antigo (web-service-nfe)
                    "fd71e3ecbb47409e37c63cf300a09d5d",   # NT 2026.010, novembro/2026 (bwWeb_aws-git)
                    "01bea2d24631187b8eead5eb1cfbe7e8",   # NT 2026.010, novembro/2026 (ipack-git)
                    "42ed78b7ce9236e49f6694c136c18b11",   # 28/12/2026, sem os pontinhos nas colunas de tributos
                    "7c1449a5a476c62222987e3c5c13080e",   # 28/12/2026, sem os pontinhos em CST/CFOP
                    "0e22f4fde061645c2a0c1d47a9759dbd",   # 29/12/2026, antes do preço com IBS/CBS/IS
                    "49b5f17cc46f48f598d19b2c37252304",   # 29/12/2026, título do quadro com fundo cinza
                    "4574867f5b5b160a6ed063eb926824f6"},  # modelo atual
}

IGNORAR = {"target", "node_modules", "build", "dist", "out", ".git", ".idea", ".svn"}


def fmt_versao(v):
    return f"v{v[0]}.{v[1]:02d}" if v else ""


def git(pasta, *args):
    try:
        return subprocess.run(["git", "-C", pasta, *args], capture_output=True, check=True).stdout.decode(
            "utf-8", "replace").strip()
    except (OSError, subprocess.CalledProcessError):
        return ""


# ------------------------------------------------------------------ Portal da NF-e
def consultar_portal(url, meses):
    """NTs de DANFE do portal (só a versão mais recente de cada número); None se não deu para ler."""
    with tempfile.TemporaryDirectory() as tmp:
        cookies = os.path.join(tmp, "cookies")   # o portal redireciona até aceitar o cookie
        try:
            pagina = subprocess.run(["curl", "-sfL", "--max-time", "30", "-A", "Mozilla/5.0", "-c", cookies,
                                     "-b", cookies, url], capture_output=True, check=True).stdout.decode("utf-8", "replace")
        except (OSError, subprocess.CalledProcessError):
            return None
    itens = re.findall(r'<a target="_blank" href="(exibirArquivo\.aspx\?conteudo=[^"]+)">'
                       r'<span class="tituloConteudo">(.*?)</span></a><br />(.*?)<br />', pagina, re.S)
    if not itens:
        return None

    def texto(f):
        return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", f))).strip()

    limite = datetime.date.today() - datetime.timedelta(days=round(meses * 30.44))
    mapeadas = {r["numero"] for r in REGRAS}
    nts = {}
    for href, titulo, assunto in itens:
        titulo, assunto = texto(titulo), texto(assunto)
        num = re.search(r"(\d{4}\.\d{3})", titulo)
        pub = re.search(r"Publicada em (\d{2})/(\d{2})/(\d{4})", titulo)
        if not num or not pub:
            continue
        numero = num.group(1)
        publicada = datetime.date(int(pub.group(3)), int(pub.group(2)), int(pub.group(1)))
        if numero not in mapeadas and (publicada < limite or not re.search(r"(?i)danfe", titulo + " " + assunto)):
            continue
        v = re.search(r"(?i)v(?:ers[aã]o)?\.?\s*(\d+)\.(\d+)", titulo[num.end():])
        versao = (int(v.group(1)), int(v.group(2))) if v else None
        if numero in nts and (publicada, versao or ()) <= (nts[numero]["_data"], nts[numero]["_versao"] or ()):
            continue
        valor = href.split("conteudo=", 1)[1].replace(" ", "+")
        nts[numero] = {"numero": numero, "_data": publicada, "_versao": versao, "assunto": assunto,
                       "link": "https://www.nfe.fazenda.gov.br/portal/exibirArquivo.aspx?conteudo="
                               + urllib.parse.quote(valor, safe="")}
    return nts


def situacao_nts(portal):
    """Junta REGRAS e portal: cada NT com a situação do mapeamento."""
    saida = []
    for r in REGRAS:
        p = (portal or {}).get(r["numero"])
        if p and p["_versao"] and p["_versao"] > r["versao"]:
            cor = "erro"
            sit = (f"portal já está na {fmt_versao(p['_versao'])}: mapear os campos da versão nova "
                   f"(a comparação abaixo usa a {fmt_versao(r['versao'])})")
        elif p:
            cor, sit = "ok", "campos mapeados"
        else:
            cor, sit = "aviso", "campos mapeados; versão atual não confirmada no portal"
        saida.append({"numero": r["numero"], "versao": fmt_versao(r["versao"]), "assunto": r["titulo"],
                      "prazo": r["prazo"], "data": p["_data"].isoformat() if p else "",
                      "link": p["link"] if p else "", "cor": cor, "situacao": sit,
                      "conferir": [{"arquivo": q, "item": i, "aviso": av} for q, i, _, av in r["conferir"]]})
    mapeadas = {r["numero"] for r in REGRAS}
    for p in sorted((portal or {}).values(), key=lambda x: x["_data"], reverse=True):
        if p["numero"] in mapeadas:
            continue
        if re.search(r"(?i)simplificado", p["assunto"]):
            cor, sit = "info", "DANFE Simplificado: outro modelo, não comparado com estes layouts"
        else:
            cor, sit = "erro", "NT de DANFE ainda sem regras: ler o PDF e mapear campos em danfe_layouts_nfe.py"
        saida.append({"numero": p["numero"], "versao": fmt_versao(p["_versao"]), "assunto": p["assunto"],
                      "prazo": "ver o PDF", "data": p["_data"].isoformat(), "link": p["link"],
                      "cor": cor, "situacao": sit, "conferir": []})
    return saida


# ------------------------------------------------------------------ Layouts
def procurar_layouts(base):
    """{pasta do projeto: {pasta dos layouts: {nome: {extensão: caminho}}}}"""
    projetos = {}
    for atual, pastas, arquivos in os.walk(base):
        pastas[:] = sorted(p for p in pastas if p not in IGNORAR)
        nomes = [a for a in arquivos if re.fullmatch(r"(?i)danfe.*\.(jrxml|jasper)", a)]
        partes = os.path.relpath(atual, base).split(os.sep)
        if not nomes or "src" not in partes:
            continue
        # Raiz do projeto: a pasta com .git acima dos layouts ou, sem git, a que contém o src/
        raiz = os.path.join(base, *partes[:partes.index("src")])
        p = raiz
        while os.path.abspath(p) != os.path.abspath(base):
            if os.path.exists(os.path.join(p, ".git")):
                raiz = p
                break
            p = os.path.dirname(p)
        grupo = projetos.setdefault(raiz, {}).setdefault(atual, {})
        for a in nomes:
            nome, ext = os.path.splitext(a)
            grupo.setdefault(nome, {})[ext.lower()[1:]] = os.path.join(atual, a)
    return projetos


def ler_jrxml(caminho):
    """(campos {nome: caminho no XML}, texto de todas as expressões, [textos fixos])"""
    campos, expressoes, fixos = {}, [], []
    for el in ET.parse(caminho).getroot().iter():
        if not isinstance(el.tag, str):
            continue
        tag = el.tag.rsplit("}", 1)[-1]
        if tag == "field":
            desc = next((f.text or "" for f in el if f.tag.rsplit("}", 1)[-1] == "fieldDescription"), "")
            campos[el.get("name", "")] = desc.strip()
        elif tag.endswith("Expression"):
            expressoes.append(el.text or "")
        elif tag == "text" and (el.text or "").strip():
            fixos.append(el.text)
    return campos, "\n".join(expressoes), fixos


def atende(regra, caminho):
    partes = [re.sub(r"^.*::", "", p) for p in re.split(r"[/|]+", caminho) if p]
    alvo = regra.split("/")
    if not partes or partes[-1] != alvo[-1]:
        return False
    resto = iter(partes)
    return all(t in resto for t in alvo)


def analisar(nome, arqs):
    r = {"nome": nome, "jrxml": arqs.get("jrxml", ""), "jasper": arqs.get("jasper", ""), "nts": [],
         "jasper_cor": "ok", "jasper_situacao": "em dia com o jrxml", "erro": ""}
    if not r["jrxml"]:
        r["erro"] = "só existe o .jasper: sem o .jrxml não dá para comparar nem alterar"
        return r
    try:
        campos, expressoes, fixos = ler_jrxml(r["jrxml"])
    except (OSError, ET.ParseError) as e:
        r["erro"] = f"não foi possível ler o .jrxml ({e})"
        return r
    usados = {n: c for n, c in campos.items() if f"$F{{{n}}}" in expressoes}
    for regra in REGRAS:
        if nome.lower() not in regra["campos"]:
            continue
        faltas, inseridos, exigidos = [], [], regra["campos"][nome.lower()]
        for tipo, item, rotulo, caminhos in exigidos:
            presente = next((c for c in caminhos if any(atende(c, x) for x in usados.values())), None)
            if presente:
                inseridos.append({"item": item, "campo": rotulo, "tag": presente})
                continue
            declarado = any(atende(c, x) for c in caminhos for x in campos.values())
            faltas.append({"tipo": tipo, "item": item, "campo": rotulo, "tag": caminhos[0],
                           "declarado": declarado})
        # O layout do modelo já calcula os valores comerciais (variável SOMAR_TRIBUTOS)
        conferir = [{"item": i, "aviso": av} for arq, i, c, av in regra["conferir"]
                    if "SOMAR_TRIBUTOS}" not in expressoes and arq == nome.lower() and any(atende(c, x) for x in usados.values())]
        r["nts"].append({"numero": regra["numero"], "versao": fmt_versao(regra["versao"]),
                         "exigidos": len(exigidos), "faltas": faltas, "inseridos": inseridos, "conferir": conferir})
    if not r["jasper"]:
        r["jasper_cor"], r["jasper_situacao"] = "aviso", "não existe: compilar o jrxml"
    else:
        # O .jasper é um objeto Java serializado: os textos aparecem nele em UTF-8
        with open(r["jasper"], "rb") as f:
            binario = f.read()
        sem_campo = [c for c in campos.values() if c and c.encode("utf-8") not in binario]
        sem_texto = list(dict.fromkeys(t.strip() for t in fixos if t.encode("utf-8") not in binario))
        if sem_campo:
            r["jasper_cor"] = "erro"
            r["jasper_situacao"] = f"desatualizado: {len(sem_campo)} campo(s) do jrxml não estão nele; recompilar"
        elif sem_texto:
            r["jasper_cor"] = "aviso"
            r["jasper_situacao"] = (f"{len(sem_texto)} texto(s) diferente(s) do jrxml (ex.: \"{sem_texto[0]}\"); "
                                    "conferir acentos do jrxml antes de recompilar")
    return r


def falta_campo(a):
    """Falta campo obrigatório ou condicional no .jrxml?"""
    return any(f["tipo"] != "facultativo" for n in a["nts"] for f in n["faltas"])


def md5_arquivo(caminho):
    with open(caminho, "rb") as f:
        return hashlib.md5(f.read()).hexdigest()


def precisa_trocar(arquivos):
    """Falta campo exigido por NT ou o layout é uma versão conhecida mais antiga que a do modelo?"""
    for a in arquivos:
        conhecidos = MODELOS_CONHECIDOS.get(a["nome"].lower())
        modelo = os.path.join(MODELO_DIR, a["nome"].lower() + ".jrxml")
        if falta_campo(a):
            return True
        if conhecidos and a["jrxml"] and os.path.isfile(modelo):
            atual = md5_arquivo(a["jrxml"])
            if atual in conhecidos and atual != md5_arquivo(modelo):
                return True
    return False


def versoes_jasper(raiz):
    """Versões do JasperReports nos pom.xml do projeto."""
    versoes = set()
    for atual, pastas, arquivos in os.walk(raiz):
        pastas[:] = [p for p in pastas if p not in IGNORAR and p != "src"]
        if "pom.xml" in arquivos:
            with open(os.path.join(atual, "pom.xml"), encoding="utf-8", errors="replace") as f:
                pom = re.sub(r"<!--.*?-->", "", f.read(), flags=re.S)
            versoes.update(re.findall(r"<artifactId>jasperreports</artifactId>\s*<version>([^<]+)</version>", pom))
    return versoes


def motivo_manual(raiz, pasta, arquivos):
    """Por que os layouts da pasta não podem ser trocados pelo modelo ("" = podem)."""
    por_nome = {a["nome"].lower(): a for a in arquivos}
    for nome in MODELOS_CONHECIDOS:
        modelo = {e: os.path.join(MODELO_DIR, f"{nome}.{e}") for e in ("jrxml", "jasper")}
        if not all(os.path.isfile(m) for m in modelo.values()):
            return f"modelo {nome} não encontrado em {MODELO_DIR}"
        m = analisar(nome, modelo)
        if m["erro"] or falta_campo(m) or m["jasper_cor"] != "ok":
            return "o modelo (danfe_modelo_nfe) ainda não atende às NTs mapeadas"
        a = por_nome.get(nome)
        if not a or not a["jrxml"] or not a["jasper"]:
            return f"{nome}.jrxml ou {nome}.jasper não existe no projeto"
        if md5_arquivo(a["jrxml"]) not in MODELOS_CONHECIDOS[nome]:
            return f"{nome}.jrxml foi personalizado (não é uma versão conhecida)"
    versoes = versoes_jasper(raiz)
    if versoes != {JASPER_MODELO}:
        return f"usa JasperReports {', '.join(sorted(versoes)) or '?'}; o modelo é da {JASPER_MODELO}"
    caminhos = [por_nome[n][e] for n in MODELOS_CONHECIDOS for e in ("jrxml", "jasper")]
    if not git(raiz, "ls-files", "--error-unmatch", "--", *caminhos):
        return "arquivos fora do git: não haveria como desfazer"
    if git(raiz, "status", "--porcelain", "--", *caminhos):
        return "há alterações não commitadas nesses arquivos"
    return ""


def aplicar(raiz):
    """Troca os layouts do projeto pelo modelo. Só chamado depois da confirmação do usuário."""
    raiz = os.path.abspath(raiz)
    # Em projeto com módulos (ex.: ipack-git/IPACK Web), os layouts vêm agrupados pelo módulo
    grupos = {pasta: arqs for g in procurar_layouts(raiz).values() for pasta, arqs in g.items()}
    if not grupos:
        print("  - Layouts do DANFE: o projeto não tem danfe*.jrxml.")
        return 0
    ok = True
    for pasta, arqs in sorted(grupos.items()):
        rel = os.path.relpath(pasta, raiz)
        arquivos = [analisar(n, e) for n, e in sorted(arqs.items())]
        if not precisa_trocar(arquivos):
            print(f"  - {VERDE}Layouts do DANFE já atendem às NTs mapeadas e estão na versão do modelo: nada a alterar ({rel}).{RESET}")
            continue
        motivo = motivo_manual(raiz, pasta, arquivos)
        if motivo:
            print(f"  - {AMARELO}Layouts do DANFE NÃO alterados ({rel}): {motivo}. Altere à mão.{RESET}")
            ok = False
            continue
        for a in arquivos:
            if a["nome"].lower() in MODELOS_CONHECIDOS:
                for e in ("jrxml", "jasper"):
                    shutil.copyfile(os.path.join(MODELO_DIR, f"{a['nome'].lower()}.{e}"), a[e])
        depois = [analisar(n, e) for n, e in sorted(arqs.items())]
        if any(a["erro"] or falta_campo(a) or a["jasper_cor"] != "ok" for a in depois):
            print(f"  - {VERMELHO}Layouts do DANFE trocados, mas a conferência falhou ({rel}): revise antes de commitar.{RESET}")
            ok = False
            continue
        nts = ", ".join(f"NT {r['numero']} {fmt_versao(r['versao'])}" for r in REGRAS)
        print(f"  - {VERDE}Layouts do DANFE atualizados ({nts}) em {rel}:{RESET}")
        print("      " + ", ".join(f"{n}.{e}" for n in MODELOS_CONHECIDOS for e in ("jrxml", "jasper")))
        print("    (Alteração NÃO commitada: gere um DANFE de teste antes de commitar.)")
    return 0 if ok else 2


def resumo_arquivo(a):
    """(cor, texto) da situação do .jrxml."""
    if a["erro"]:
        return "erro", a["erro"]
    if not a["nts"]:
        return "info", "sem regra de NT para este arquivo"
    faltas = [f for n in a["nts"] for f in n["faltas"]]
    conta = {t: sum(1 for f in faltas if f["tipo"] == t) for t in ("obrigatorio", "condicional", "facultativo")}
    conferir = sum(len(n["conferir"]) for n in a["nts"])
    partes = [f"{q} {rot}" for q, rot in ((conta["obrigatorio"], "obrigatório(s)"),
                                          (conta["condicional"], "condicional(is)"),
                                          (conta["facultativo"], "facultativo(s)")) if q]
    if conta["obrigatorio"] or conta["condicional"]:
        cor, txt = ("erro" if conta["obrigatorio"] else "aviso"), "alterar o jrxml: falta " + ", ".join(partes)
    elif conferir:
        cor, txt = "aviso", "campos presentes" + (f" (falta {partes[0]})" if partes else "")
    elif not sum(n["exigidos"] for n in a["nts"]):
        cor, txt = "ok", "nenhum campo novo exigido"
    else:
        cor, txt = "ok", "campos presentes" + (f" (falta {partes[0]})" if partes else "")
    return cor, txt + (f"; {conferir} regra(s) de cálculo a conferir" if conferir else "")


def texto_aplicacao(p):
    if p["motivo_manual"]:
        return f"Alteração manual: {p['motivo_manual']}."
    return "O script pode alterar: responda S à pergunta de atualização e selecione este projeto."


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--aplicar", default="", metavar="DIR")
    ap.add_argument("--base", default="")
    ap.add_argument("--nt-url", default="")
    ap.add_argument("--meses", type=int, default=12)
    ap.add_argument("--json", default="")
    a = ap.parse_args()
    if a.aplicar:
        return aplicar(a.aplicar)
    if not a.base or not a.nt_url:
        ap.error("informe --base e --nt-url (ou --aplicar)")
    base = os.path.abspath(a.base)

    portal = consultar_portal(a.nt_url, a.meses)
    nts = situacao_nts(portal)
    projetos = []
    for raiz, grupos in sorted(procurar_layouts(base).items(), key=lambda x: x[0].lower()):
        tem_git = os.path.exists(os.path.join(raiz, ".git"))
        for pasta, arqs in sorted(grupos.items()):
            arquivos = [analisar(n, e) for n, e in sorted(arqs.items())]
            for x in arquivos:
                x["cor"], x["situacao"] = resumo_arquivo(x)
            alterar = precisa_trocar(arquivos)
            motivo = motivo_manual(raiz, pasta, arquivos) if alterar else ""
            if alterar and not motivo and os.path.dirname(raiz) != base:
                motivo = "não aparece no menu do script, que só lista projetos direto na pasta base"
            projetos.append({"alterar": alterar, "motivo_manual": motivo, "nome": os.path.relpath(raiz, base), "git": tem_git,
                             "branch": git(raiz, "rev-parse", "--abbrev-ref", "HEAD") if tem_git else "",
                             "pasta": pasta, "pasta_rel": os.path.relpath(pasta, raiz), "arquivos": arquivos})
    dados = {"titulo": TITULO, "nt_url": a.nt_url, "portal_ok": portal is not None, "nts": nts,
             "projetos": projetos}
    if a.json:
        with open(a.json, "w", encoding="utf-8") as f:
            json.dump(dados, f, ensure_ascii=False)

    # ---- terminal
    cores = {"ok": VERDE, "aviso": AMARELO, "erro": VERMELHO, "info": CINZA}
    print()
    print(f"{AZUL}--- {TITULO} ---{RESET}")
    if portal is None:
        print(f"  - {AMARELO}Não foi possível ler o Portal da NF-e (sem conexão ou a página mudou): "
              f"comparação feita só com as regras já mapeadas.{RESET}")
    for n in nts:
        data = datetime.date.fromisoformat(n["data"]).strftime("%d/%m/%Y") if n["data"] else "—"
        print(f"  - NT {n['numero']} {n['versao']} (publicada em {data}; prazo: {n['prazo']}): "
              f"{cores[n['cor']]}{n['situacao']}{RESET}")
        print(f"      {CINZA}{n['assunto']}{RESET}")
        if n["link"]:
            print(f"      Download: {n['link']}")
        for c in n["conferir"]:
            print(f"      Regra de cálculo a conferir ({c['arquivo']}.jrxml, item {c['item']}): {c['aviso']}")
    if not projetos:
        print(f"  - Nenhum danfe*.jrxml/danfe*.jasper encontrado em {base}.")
    for p in projetos:
        print()
        print(f"  - Projeto {p['nome']} ({p['branch'] or 'cópia sem git, só informação'}): {p['pasta_rel']}")
        if p["alterar"]:
            print(f"      {AMARELO}{texto_aplicacao(p)}{RESET}")
        for x in p["arquivos"]:
            print(f"      {cores[x['cor']]}{x['nome']}.jrxml: {x['situacao']}{RESET}")
            for n in x["nts"]:
                for tipo in ("obrigatorio", "condicional", "facultativo"):
                    tags = [f["tag"] + (" (declarado, não impresso)" if f["declarado"] else "")
                            for f in n["faltas"] if f["tipo"] == tipo]
                    if tags:
                        print(f"          NT {n['numero']} {tipo}: {', '.join(tags)}")
            if x["jasper_cor"] != "ok" and not x["erro"]:
                print(f"          {cores[x['jasper_cor']]}{x['nome']}.jasper: {x['jasper_situacao']}{RESET}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
