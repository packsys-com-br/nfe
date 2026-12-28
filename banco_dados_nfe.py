#!/usr/bin/env python3
"""Banco de dados x biblioteca: o que conferir ou incluir no pacote Oracle que monta o XML da NF-e.

Chamado pelo aplicar_patches_git_nfe.sh (show_banco_dados), nos dois modos, na raiz do fork, com:
  --config ARQUIVO      JSON com os dados internos do banco: owner, pacote, xml_gravado_em, pasta_xml e o
                        código a incluir. Fica fora do git (BANCO_CONFIG), porque os forks são públicos:
                        não escreva nomes nem código do banco neste arquivo
  --de vX --para vY     versões cujos schemas (XSD) da NF-e são comparados
  --json SAIDA          dados estruturados para o relatório HTML (opcional)

A nota de emissão mais recente de pasta_xml mostra quais campos o banco já gera: só nomes de campos e a data da
nota saem no relatório. O XML da NF-e sai pronto do banco; a biblioteca só o lê, assina e envia. Campo
que o banco não gera não chega à SEFAZ nem ao DANFE, mesmo com a biblioteca atualizada.
Só orientação: não acessa o banco; o que ele já gera só é visto pelo XML de exemplo. As consultas são SELECTs para rodar à mão.

NT NOVA: inclua o que o banco precisa mudar em ORIENTACOES. As tags novas dos schemas são listadas sozinhas.
"""
import argparse
import json
import os
import re
import subprocess
import sys
import xml.etree.ElementTree as ET

AZUL, VERDE, AMARELO, CINZA, RESET = "\033[0;34m", "\033[0;32m", "\033[1;33m", "\033[0;90m", "\033[0m"
TITULO = "Banco de dados x biblioteca Fincatto: o que ajustar no Oracle"
VALIDADOR = "src/main/java/com/fincatto/documentofiscal/validadores/DFXMLValidador.java"
SCHEMAS = "src/main/resources/"
XS = "{http://www.w3.org/2001/XMLSchema}"

# tags: (elemento pai, tag) procurados no XML de exemplo
# acao: incluir (toda nota) | revisar (já existe, muda o cálculo) | condicional (só em algumas operações)
ORIENTACOES = [
    {"campo": "vNFTot", "tags": [("total", "vNFTot")], "acao": "incluir", "nt": "NT 2026.010 v1.10 (item 4.11) e NT 2026.008 v1.02",
     "prazo": "facultativo por enquanto; a NT 2026.010 prevê que será obrigatório",
     "onde": "último elemento de <total>, logo depois de </IBSCBSTot>",
     "valor": "soma dos vItem de todos os itens da nota, com 2 casas decimais",
     "obs": "O DANFE novo imprime este campo em VALOR TOTAL DA NOTA; sem ele, imprime o vNF."},
    {"campo": "vItem", "tags": [("det", "vItem")], "acao": "revisar", "nt": "NT 2026.008 v1.02 (regras VB01-10 e VB01-20)",
     "prazo": "notas emitidas a partir de 2027 (validação da SEFAZ: implementação futura)",
     "onde": "em cada <det>, onde o vItem já é gerado",
     "valor": "a partir de 2027 inclui IBS, CBS e IS (e o IBS/CBS monofásico); em 2025 e 2026 esses tributos não entram",
     "obs": "Confirme antes com o fiscal se o vProd de 2027 já inclui IBS, CBS e IS: a NT 2026.008 se contradiz. "
            "Se já incluir, somar de novo deixa o valor em dobro."},
    {"campo": "vUnComLiq e vProdLiq", "tags": [("prod", "vUnComLiq"), ("prod", "vProdLiq")], "acao": "incluir", "nt": "NT 2026.008 v1.02 (I11b e I11c)",
     "prazo": "produção desde 14/12/2026, opcional; a NT avisa que será obrigatório",
     "onde": "em <prod>, os dois juntos, logo depois de vProd e antes de cEANTrib",
     "valor": "preço unitário e total do item sem nenhum tributo; vProdLiq = vUnComLiq x qCom (tolerância de 0,01)",
     "obs": "Se informar em algum item, vProdLiqTot passa a ser obrigatório."},
    {"campo": "vProdLiqTot", "tags": [("total", "vProdLiqTot")], "acao": "incluir", "nt": "NT 2026.008 v1.02 (W01a)",
     "prazo": "junto com o vProdLiq",
     "onde": "primeiro elemento de <total>, antes de <ICMSTot>",
     "valor": "soma dos vProdLiq dos itens", "obs": ""},
    {"campo": "gIBSCBSMono", "tags": [("IBSCBS", "gIBSCBSMono")], "acao": "condicional", "nt": "NT 2026.010 v1.10 (item 4.4)",
     "prazo": "só para itens com tributação monofásica (ex.: combustíveis)",
     "onde": "em <IBSCBS> do item, no lugar de gIBSCBS",
     "valor": "por quantidade (adRemIBS, adRemCBS) ou percentual (pAliqMonoUF, pAliqMonoMun, pAliqMonoCBS)",
     "obs": "Se a empresa não vende esses produtos, não há o que fazer."},
    {"campo": "adRemIS, uTrib e qTrib", "tags": [("IS", "adRemIS"), ("IS", "uTrib"), ("IS", "qTrib")], "acao": "condicional", "nt": "NT 2026.010 v1.10 (item 4.5)",
     "prazo": "só para itens com Imposto Seletivo por unidade de medida",
     "onde": "em <IS> do item, depois de pIS e antes de vIS",
     "valor": "alíquota em reais por unidade, unidade e quantidade tributáveis",
     "obs": "Se a empresa não vende esses produtos, não há o que fazer."},
]


def git_show(ref, caminho):
    try:
        return subprocess.run(["git", "show", f"{ref}:{caminho}"], capture_output=True, check=True).stdout
    except (OSError, subprocess.CalledProcessError):
        return b""


def ler_schema(ref):
    """(pacote, {(elemento pai, tag): (obrigatória, descrição)}) dos XSDs da NF-e na versão."""
    m = re.search(r'PACOTE_NFE400\s*=\s*"([^"]+)"', git_show(ref, VALIDADOR).decode("utf-8", "replace"))
    if not m:
        return "", {}
    tags = {}

    def percorrer(no, pai):
        for filho in no:
            novo_pai = pai
            if filho.tag == XS + "element" and filho.get("name"):
                doc = filho.find(f"{XS}annotation/{XS}documentation")
                texto = re.sub(r"\s+", " ", "".join(doc.itertext())).strip() if doc is not None else ""
                tags.setdefault((pai, filho.get("name")), (filho.get("minOccurs", "1") != "0", texto))
                novo_pai = filho.get("name")
            elif filho.tag == XS + "complexType" and filho.get("name"):
                novo_pai = "tipo " + filho.get("name")
            percorrer(filho, novo_pai)

    for arq in ("leiauteNFe_v4.00.xsd", "DFeTiposBasicos_v1.00.xsd"):
        conteudo = git_show(ref, f"{SCHEMAS}{m.group(1)}/{arq}")
        if conteudo:
            percorrer(ET.fromstring(conteudo), "")
    return m.group(1).rsplit("/", 1)[-1], tags


def comparar(de, para):
    pac_de, antes = ler_schema(de)
    pac_para, depois = ler_schema(para)
    if not antes or not depois:
        return None
    nomes_antes = {t for _, t in antes}
    novas = [{"tag": t, "pai": p, "obrigatoria": ob, "descricao": d, "nome_novo": t not in nomes_antes}
             for (p, t), (ob, d) in depois.items() if (p, t) not in antes]
    return {"de": de, "para": para, "pacote_de": pac_de, "pacote_para": pac_para, "tags": novas}


def nome_local(e):
    return e.tag.rsplit("}", 1)[-1]


def ler_exemplo(pasta):
    """Tags da NF-e de emissão mais recente da pasta. Não guarda valores, chave nem nome do arquivo."""
    if not os.path.isdir(pasta):
        return {"erro": f"pasta não encontrada: {pasta}"}
    melhor = None
    for nome in sorted(os.listdir(pasta)):
        if not nome.lower().endswith(".xml"):
            continue
        try:
            raiz = ET.parse(os.path.join(pasta, nome)).getroot()
        except (OSError, ET.ParseError):
            continue
        nota = next((e for e in raiz.iter() if nome_local(e) == "infNFe"), None)
        emissao = next((e.text or "" for e in nota.iter() if nome_local(e) == "dhEmi"), "") if nota is not None else ""
        if emissao and (melhor is None or emissao > melhor[0]):
            melhor = (emissao, nota)
    if melhor is None:
        return {"erro": f"nenhum XML de NF-e em {pasta}"}
    emissao, nota = melhor
    pares = {(nome_local(pai), nome_local(f)) for pai in nota.iter() for f in pai}
    ambiente = next((e.text for e in nota.iter() if nome_local(e) == "tpAmb"), "")
    return {"erro": "", "emissao": "/".join(reversed(emissao[:10].split("-"))),
            "ambiente": "produção" if ambiente == "1" else "homologação", "pares": pares}


def situacao_no_exemplo(tags, exemplo):
    """ "vem", "parcial", "não vem" ou "" (sem XML de exemplo)."""
    if not exemplo or exemplo["erro"]:
        return ""
    achadas = sum(tuple(t) in exemplo["pares"] for t in tags)
    return "já vem" if achadas == len(tags) else "parcial" if achadas else "não vem"


def ler_config(caminho):
    """Dados internos do banco (owner, pacote, código), guardados fora do git. Sem o arquivo: textos genéricos."""
    cfg = {"owner": "SEU_OWNER", "pacote": "SEU_PACOTE", "xml_gravado_em": "", "pasta_xml": "",
           "codigo_titulo": "", "codigo_nota": "", "codigo": [], "aviso": ""}
    try:
        with open(caminho, encoding="utf-8") as f:
            cfg.update(json.load(f))
    except FileNotFoundError:
        cfg["aviso"] = f"arquivo local não encontrado ({caminho}): owner e pacote genéricos nas consultas"
    except (OSError, ValueError) as e:
        cfg["aviso"] = f"arquivo local não lido ({caminho}): {e}"
    cfg["codigo"] = [{"titulo": c["titulo"], "nota": c.get("nota", ""), "sql": "\n".join(c.get("sql", []))}
                     for c in cfg["codigo"]]
    return cfg


def consultas(owner, pacote, comp):
    filtro = f" WHERE owner = '{owner}'\n   AND name  = '{pacote}'\n   AND type  = 'PACKAGE BODY'\n"
    lista = [
        ("1. Trazer o código que monta o vItem e os totais",
         "Já traz 60 linhas antes e depois de cada ponto. Exporte o resultado completo em CSV ou TXT.",
         "WITH codigo AS (\n  SELECT line, text\n    FROM all_source\n"
         f"   WHERE owner = '{owner}'\n     AND name  = '{pacote}'\n     AND type  = 'PACKAGE BODY'\n),\n"
         "pontos AS (\n  SELECT line\n    FROM codigo\n   WHERE UPPER(text) LIKE '%IBSCBSTOT%'\n"
         "      OR UPPER(text) LIKE '%VITEM%'\n      OR UPPER(text) LIKE '%VNFTOT%'\n"
         "      OR UPPER(text) LIKE '%VPRODLIQ%'\n)\n"
         "SELECT c.line, c.text\n  FROM codigo c\n WHERE EXISTS (SELECT 1\n                 FROM pontos p\n"
         "                WHERE c.line BETWEEN p.line - 60 AND p.line + 60)\n ORDER BY c.line;"),
        ("2. Conferir se há cópias do pacote em outros owners",
         "Cada cópia em uso precisa da mesma alteração.",
         "SELECT owner, object_type, status, last_ddl_time\n  FROM all_objects\n"
         f" WHERE object_name = '{pacote}'\n ORDER BY owner, object_type;"),
        ("3. Se nada aparecer: procurar em todos os pacotes", "",
         "SELECT owner, name, type, line, text\n  FROM all_source\n WHERE UPPER(text) LIKE '%VITEM%'\n"
         "    OR UPPER(text) LIKE '%IBSCBSTOT%'\n ORDER BY owner, name, type, line;"),
    ]
    nomes = sorted({t["tag"] for t in comp["tags"] if t["nome_novo"]}) if comp else []
    if nomes:
        lista.append((f"4. Conferir se o banco já gera as tags novas da {comp['para']}",
                      "Tag que não aparecer no resultado ainda não é gerada pelo pacote.",
                      "SELECT line, text\n  FROM all_source\n" + filtro + "   AND ("
                      + "\n     OR ".join(f"UPPER(text) LIKE '%{n.upper()}%'" for n in nomes) + ")\n ORDER BY line;"))
    return [{"titulo": t, "nota": n, "sql": s} for t, n, s in lista]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", required=True)
    ap.add_argument("--de", default="")
    ap.add_argument("--para", default="")
    ap.add_argument("--json", default="")
    a = ap.parse_args()

    comp = comparar(a.de, a.para) if a.de and a.para else None
    cfg = ler_config(a.config)
    exemplo = ler_exemplo(os.path.expanduser(cfg["pasta_xml"])) if cfg["pasta_xml"] else None
    orientacoes = [dict(o, no_xml=situacao_no_exemplo(o["tags"], exemplo)) for o in ORIENTACOES]
    dados = {"titulo": TITULO, **{k: cfg[k] for k in (
        "owner", "pacote", "xml_gravado_em", "codigo_titulo", "codigo_nota", "codigo", "aviso")}, "orientacoes": orientacoes,
             "exemplo": {k: v for k, v in exemplo.items() if k != "pares"} if exemplo else None, 
             "comparacao": comp, "consultas": consultas(cfg["owner"], cfg["pacote"], comp)}
    if a.json:
        with open(a.json, "w", encoding="utf-8") as f:
            json.dump(dados, f, ensure_ascii=False)

    print()
    print(f"{AZUL}--- {TITULO} ---{RESET}")
    if cfg["aviso"]:
        print(f"  - {AMARELO}{cfg['aviso']}.{RESET}")
    print(f"  - O XML da NF-e é montado no Oracle, em {cfg['owner']}.{cfg['pacote']} (PACKAGE BODY)"
          + (f", e gravado em {cfg['xml_gravado_em']}." if cfg["xml_gravado_em"] else "."))
    print("    A biblioteca só lê, assina e envia: campo novo precisa ser gerado lá.")
    print(f"    {CINZA}Só orientação: o script não acessa o banco. Confira se o pacote já gera cada campo.{RESET}")
    if exemplo:
        print(f"  - {AMARELO}XML de exemplo: {exemplo['erro']}.{RESET}" if exemplo["erro"] else
              f"  - XML de exemplo: nota de {exemplo['emissao']} ({exemplo['ambiente']}), a mais recente da pasta.")
    for o in orientacoes:
        print(f"  - {AMARELO if o['acao'] != 'condicional' else CINZA}{o['campo']} ({o['acao']}){RESET}: {o['nt']}")
        print(f"      Onde:  {o['onde']}")
        print(f"      Valor: {o['valor']}")
        print(f"      Prazo: {o['prazo']}")
        if o["no_xml"]:
            print(f"      No XML de exemplo: {o['no_xml']}")
        if o["obs"]:
            print(f"      {CINZA}{o['obs']}{RESET}")
    if comp:
        print(f"  - Tags novas no schema da NF-e, {comp['de']} ({comp['pacote_de']}) → {comp['para']} ({comp['pacote_para']}): "
              + (", ".join(dict.fromkeys(t["tag"] for t in comp["tags"])) or "nenhuma") + ".")
        if comp["tags"]:
            print(f"    {CINZA}Nem toda tag nova é obrigatória: muitas valem só para operações específicas.{RESET}")
    elif a.de and a.para:
        print(f"  - {AMARELO}Não foi possível comparar os schemas de {a.de} e {a.para}.{RESET}")
    for titulo, nota, blocos in ((cfg["codigo_titulo"], cfg["codigo_nota"], cfg["codigo"]),
                                 ("Consultas para localizar o código no banco (só leitura)", "", dados["consultas"])):
        if not blocos:
            continue
        print(f"  - {titulo}:")
        if nota:
            print(f"    {AMARELO}{nota}{RESET}")
        for c in blocos:
            print(f"      {c['titulo']}")
            if c["nota"]:
                print(f"      {CINZA}{c['nota']}{RESET}")
            if c["sql"]:
                print("\n".join("          " + l for l in c["sql"].splitlines()))
    return 0


if __name__ == "__main__":
    sys.exit(main())
