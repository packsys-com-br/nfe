#!/usr/bin/env python3
"""Gera o relatório HTML do aplicar_patches_git_nfe.sh.

Chamado pelo próprio script ao final da execução (finish_relatorio), com:
  --modo         sincronizacao | cronograma
  --log          tudo o que apareceu no terminal (com as cores ANSI)
  --json         dados estruturados do cronograma/NTs (só no modo cronograma)
  --saida        arquivo HTML a gerar
  --codigo-saida código de saída do script (diferente de 0 = terminou com erro)

O HTML é um arquivo único, sem dependências externas (abre sem internet). A
exportação para PDF usa a impressão do navegador ("Salvar como PDF"), com folha
de estilo própria para impressão: tudo, só o que está filtrado ou uma seção.
"""
import argparse
import datetime
import html
import json
import os
import re
import subprocess

GITHUB_REPO = "https://github.com/fincatto/nfe"
MESES = ["janeiro", "fevereiro", "março", "abril", "maio", "junho", "julho", "agosto",
         "setembro", "outubro", "novembro", "dezembro"]
ANSI = re.compile(r"\x1b\[([0-9;]*)m")
CORES_ANSI = {"0;34": "azul", "0;32": "ok", "1;33": "aviso", "0;31": "erro", "0;90": "cinza"}


def esc(txt):
    return html.escape(str(txt), quote=True)


# ------------------------------------------------------------------ leitura do log
def ler_log(caminho):
    """Lê o log do terminal: lista de linhas, cada uma uma lista de (cor, texto)."""
    try:
        with open(caminho, encoding="utf-8", errors="replace") as f:
            bruto = f.read()
    except OSError:
        return []
    linhas = []
    for linha in bruto.split("\n"):
        # Barras de progresso reescrevem a linha com \r: fica só o último estado
        if "\r" in linha.rstrip("\r"):
            linha = linha.rstrip("\r").split("\r")[-1]
        linha = linha.rstrip("\r")
        segmentos, cor, pos = [], "", 0
        for m in ANSI.finditer(linha):
            if m.start() > pos:
                segmentos.append((cor, linha[pos:m.start()]))
            cor = CORES_ANSI.get(m.group(1), "")
            pos = m.end()
        if pos < len(linha):
            segmentos.append((cor, linha[pos:]))
        linhas.append(segmentos)
    while linhas and not "".join(t for _, t in linhas[-1]).strip():
        linhas.pop()
    return linhas


def texto_linha(segmentos):
    return "".join(t for _, t in segmentos)


def linkify(txt):
    """Escapa o texto e transforma URLs, PRs (#1234) e hashes de commit em links."""
    partes = re.split(r"(https?://[^\s<>\"')]+)", txt)
    saida = []
    for i, parte in enumerate(partes):
        if i % 2 == 1:
            saida.append(f'<a href="{esc(parte)}" target="_blank" rel="noopener">{esc(parte)}</a>')
            continue
        parte = esc(parte)
        parte = re.sub(r"(?<![\w&])#(\d{2,6})\b",
                       lambda m: f'<a href="{GITHUB_REPO}/pull/{m.group(1)}" target="_blank" '
                                 f'rel="noopener">#{m.group(1)}</a>', parte)
        saida.append(parte)
    return "".join(saida)


def html_segmentos(segmentos, links=True):
    out = []
    for cor, txt in segmentos:
        conteudo = linkify(txt) if links else esc(txt)
        out.append(f'<span class="t-{cor}">{conteudo}</span>' if cor else conteudo)
    linha = "".join(out)
    # Hash de commit no início de uma linha de lista de commits ("    1a2b3c4 ...")
    return re.sub(r"^(\s{2,})([0-9a-f]{7,12})(?=\s)",
                  lambda m: f'{m.group(1)}<a class="hash" href="{GITHUB_REPO}/commit/{m.group(2)}" '
                            f'target="_blank" rel="noopener">{m.group(2)}</a>', linha)


# --------------------------------------------------- seções a partir da saída do terminal
def eh_titulo(segmentos):
    """Linha inteira em azul = título de seção (é assim que o script imprime os títulos)."""
    com_texto = [(c, t) for c, t in segmentos if t.strip()]
    return bool(com_texto) and all(c == "azul" for c, _ in com_texto)


def secoes_do_log(linhas):
    """Divide o log em seções [(nível, título, [linhas])] pelos títulos em azul."""
    secoes = [[2, "Início da execução", []]]
    for seg in linhas:
        txt = texto_linha(seg)
        limpo = txt.strip()
        if re.fullmatch(r"=+", limpo) or "Verificador de Sincronização" in limpo:
            continue
        if eh_titulo(seg):
            nivel = 2 if not txt.startswith(" ") else 3
            titulo = re.sub(r"^-+\s*|\s*-+$", "", limpo)
            secoes.append([nivel, titulo, []])
        else:
            secoes[-1][2].append(seg)
    return [s for s in secoes if s[2] or s[0] == 2 and s[1] != "Início da execução"]


# Listas de commits ("hash (#PR) (autor) (data) mensagem") e de PRs ("(#PR) (autor) (data) título")
RE_COMMIT = re.compile(r"^\s{4}([0-9a-f]{7,12})\s+(\(#\d+\))?\s*\(([^)]*)\)\s+\((\d{2}/\d{2}/\d{4})\)\s(.*)$")
RE_PR = re.compile(r"^\s{4}\(#(\d+)\)\s+\(([^)]*)\)\s+\((\d{2}/\d{2}/\d{4})\)\s(.*)$")
RE_ONELINE = re.compile(r"^\s{4}([0-9a-f]{7,12})\s(.*)$")


def linha_tabela(txt):
    """(tipo, células) se a linha for de uma lista de commits/PRs; senão None."""
    m = RE_COMMIT.match(txt)
    if m:
        pr = m.group(2)[2:-1] if m.group(2) else ""
        return "commit", [m.group(1), pr, m.group(3), m.group(4), m.group(5)]
    m = RE_PR.match(txt)
    if m:
        return "pr", [m.group(1), m.group(2), m.group(3), m.group(4)]
    m = RE_ONELINE.match(txt)
    if m and not re.match(r"^git ", m.group(2)):
        return "oneline", [m.group(1), m.group(2)]
    return None


def data_iso(dmy):
    """'27/11/2026' -> '2026-11-27' (chave de ordenação)."""
    d, m, a = dmy.split("/")
    return f"{a}-{m}-{d}"


def th(rotulo, tipo="texto", ordem=""):
    """Cabeçalho clicável para ordenar (ver ordenação no JS). ordem: coluna já ordenada (asc/desc)."""
    extra = f' data-ordem="{ordem}" aria-sort="{"ascending" if ordem == "asc" else "descending"}"' if ordem else ""
    return (f'<th class="ord" tabindex="0" data-tipo="{tipo}"{extra} '
            f'title="Clique para ordenar (crescente/decrescente)">{esc(rotulo)}</th>')


def td(conteudo, valor=None, classe=""):
    v = f' data-v="{esc(valor)}"' if valor is not None else ""
    c = f' class="{classe}"' if classe else ""
    return f"<td{c}{v}>{conteudo}</td>"


def html_tabela(tipo, linhas):
    lk = lambda u, t: f'<a href="{u}" target="_blank" rel="noopener">{esc(t)}</a>'
    if tipo == "commit":
        # No HTML a lista vem ordenada por data (mais antiga primeiro); empate: número do PR.
        # O terminal continua ordenado pelo número do PR.
        linhas = sorted(linhas, key=lambda l: (data_iso(l[3]), int(l[1]) if l[1] else 10 ** 9))
        cab = (th("Commit") + th("PR", "numero") + th("Autor") + th("Data", "data", "asc")
               + th("Mensagem"))
        corpo = "".join(
            "<tr>" + td(lk(f"{GITHUB_REPO}/commit/{h}", h), h, "nw")
            + td(lk(f"{GITHUB_REPO}/pull/{pr}", "#" + pr) if pr else "", pr, "nw")
            + td(esc(a), a, "nw") + td(esc(d), data_iso(d), "nw") + td(linkify(msg), msg) + "</tr>"
            for h, pr, a, d, msg in linhas)
    elif tipo == "pr":
        cab = th("PR", "numero", "asc") + th("Autor") + th("Aberto em", "data") + th("Título")
        corpo = "".join(
            "<tr>" + td(lk(f"{GITHUB_REPO}/pull/{n}", "#" + n), n, "nw") + td(esc(a), a, "nw")
            + td(esc(d), data_iso(d), "nw") + td(linkify(t), t) + "</tr>" for n, a, d, t in linhas)
    else:
        cab = th("Commit") + th("Mensagem")
        corpo = "".join("<tr>" + td(lk(f"{GITHUB_REPO}/commit/{h}", h), h, "nw") + td(linkify(m), m) + "</tr>"
                        for h, m in linhas)
    return (f'<table class="tabela lista ordenavel"><thead><tr>{cab}</tr></thead>'
            f'<tbody>{corpo}</tbody></table>')


def html_conteudo(linhas):
    """Linhas "  - ..." viram itens de status; listas de commits/PRs viram tabelas; as demais,
    bloco monoespaçado."""
    out, bloco, tabela = [], [], [None, []]

    def fecha_tabela():
        if tabela[1]:
            out.append(html_tabela(tabela[0], tabela[1]))
        tabela[0], tabela[1] = None, []

    def fecha_bloco():
        fecha_tabela()
        if bloco:
            out.append('<pre class="mono">' + "\n".join(bloco) + "</pre>")
            bloco.clear()

    for seg in linhas:
        txt = texto_linha(seg)
        if not txt.strip():
            fecha_bloco()
            continue
        lt = linha_tabela(txt)
        if lt:
            if bloco:
                fecha_bloco()
            if tabela[0] not in (None, lt[0]):
                fecha_tabela()
            tabela[0] = lt[0]
            tabela[1].append(lt[1])
            continue
        fecha_tabela()
        # Itens de status do script começam com "  - " (os subitens explicativos têm mais recuo)
        m = re.match(r"^ {0,2}- ", txt)
        if m:
            fecha_bloco()
            cores = [c for c, t in seg if t.strip() and c]
            cor = cores[0] if cores else "neutro"
            # Tira o marcador "- " do primeiro segmento que o contém (pode vir sem cor,
            # antes do texto colorido)
            sem_marcador, tirado = [], False
            for c, t in seg:
                if not tirado and re.match(r"^\s*- ", t):
                    t, tirado = re.sub(r"^\s*- ", "", t, count=1), True
                sem_marcador.append((c, t))
            out.append(f'<div class="status s-{cor}">{html_segmentos(sem_marcador)}</div>')
        else:
            bloco.append(html_segmentos(seg))
    fecha_bloco()
    return "\n".join(out)


def html_secoes_log(linhas, id_base):
    out = []
    atual = None
    for i, (nivel, titulo, conteudo) in enumerate(secoes_do_log(linhas)):
        corpo = html_conteudo(conteudo) or '<p class="vazio">(sem informações)</p>'
        if nivel == 2:
            if atual is not None:
                out.append("</section>")
            atual = f"{id_base}-{i}"
            out.append(secao_abre(atual, titulo))
            out.append(corpo)
        else:
            if atual is None:
                atual = f"{id_base}-{i}"
                out.append(secao_abre(atual, "Execução"))
            out.append(f'<div class="sub"><h3>{linkify(titulo)}</h3>{corpo}</div>')
    if atual is not None:
        out.append("</section>")
    return "\n".join(out)


def secao_abre(id_secao, titulo, extra_classe=""):
    return (f'<section class="sec {extra_classe}" id="{esc(id_secao)}">'
            f'<div class="sec-head"><h2>{linkify(titulo)}</h2>'
            f'<button class="btn btn-sec no-print" data-pdf-secao="{esc(id_secao)}" '
            f'title="Exportar só esta seção em PDF">⬇ PDF desta seção</button></div>')


def html_terminal(linhas):
    corpo = "\n".join(html_segmentos(seg) for seg in linhas) or "(saída vazia)"
    return (secao_abre("terminal", "Saída completa do terminal", "sec-terminal")
            + '<p class="nota">Exatamente o que apareceu no terminal. Fica fora do PDF geral; '
              'use o botão desta seção para exportá-la.</p>'
            + f'<details><summary>Mostrar a saída do terminal ({len(linhas)} linhas)</summary>'
              f'<pre class="terminal">{corpo}</pre></details></section>')


# ------------------------------------------------------------ modo sincronização
def resumo_sincronizacao(linhas):
    txt = "\n".join(texto_linha(seg) for seg in linhas)
    cards = []

    def busca(padrao):
        m = re.search(padrao, txt)
        return m.group(1).strip() if m else None

    local = busca(r"Versão local \(pom\.xml\):\s*(\S+)")
    ultima = busca(r"Última versão publicada \(fincatto/nfe\):\s*(\S+)")
    if local:
        cor = "ok" if "Você está na última versão" in txt else (
            "aviso" if "Existe uma versão mais recente" in txt else "info")
        cards.append(("Versão local (pom.xml)", local, cor,
                      "Na última versão" if cor == "ok" else
                      "Há versão nova disponível" if cor == "aviso" else ""))
    if ultima:
        cards.append(("Última versão publicada", ultima, "info", "fincatto/nfe"))
    prs = busca(r"Pull Requests abertos em [^:]+:\s*(\S+)")
    if prs:
        cards.append(("Pull Requests abertos", prs.replace("nenhum", "0"), "info", "no repositório original"))
    pom = re.search(r"java\.version=([^,]+), xmlsec\.version=(\S+?)\s", txt)
    if pom:
        cor = "ok" if "(OK" in txt[pom.end():pom.end() + 20] else "aviso"
        cards.append(("Java / xmlsec (pom.xml)", f"{pom.group(1)} / {pom.group(2)}", cor, ""))
    fork = re.search(r"Seu fork no GitHub \(origin/([^)]+)\) (está sincronizado|está \d+ commit\(s\) ATRÁS|tem \d+ commit)", txt)
    if fork:
        estado = fork.group(2)
        cor = "aviso" if "ATRÁS" in estado else "ok"
        cards.append(("Fork vs. upstream", "Sincronizado" if "sincronizado" in estado
                      else re.sub(r"^está |^tem ", "", estado).replace("commit(s)", "commits"), cor,
                      f"origin/{fork.group(1)}"))
    local_b = re.search(r"Sua branch local '([^']+)' (está sincronizada|está \d+ commit\(s\) ATRÁS|tem \d+ commit)", txt)
    if local_b:
        estado = local_b.group(2)
        cor = "ok" if "sincronizada" in estado else "aviso"
        cards.append(("Branch local vs. fork", "Sincronizada" if "sincronizada" in estado
                      else re.sub(r"^está |^tem ", "", estado).replace("commit(s)", "commits"),
                      cor, local_b.group(1)))
    return cards


def html_cards(cards):
    if not cards:
        return ""
    itens = "".join(
        f'<div class="card-resumo c-{cor}"><div class="cr-rotulo">{esc(r)}</div>'
        f'<div class="cr-valor">{esc(v)}</div><div class="cr-detalhe">{esc(d)}</div></div>'
        for r, v, cor, d in cards)
    return f'<div class="resumo">{itens}</div>'


# --------------------------------------------------------------- modo cronograma
def data_br(iso):
    return datetime.date.fromisoformat(iso).strftime("%d/%m/%Y")


def doc_base(nome):
    """'NFS-e · Bens imateriais' -> 'NFS-e'; 'CT-e OS' -> 'CT-e OS'."""
    return nome.split(" · ")[0].strip()


def html_nt(nt):
    pills = "".join(f'<span class="pill p-{esc(s["cor"])}">{linkify(s["texto"])}</span>'
                    for s in nt["situacoes"])
    tipos = " ".join(s["tipo"] for s in nt["situacoes"])
    busca = " ".join([nt["nome"], nt["assunto"], " ".join(s["texto"] for s in nt["situacoes"])])
    return f'''
<article class="item item-nt" data-tipo="nt" data-docs="NF-e|NFC-e" data-situacoes="{esc(tipos)}"
         data-busca="{esc(busca.lower())}">
  <div class="item-data">{data_br(nt["data"])}</div>
  <div class="item-corpo">
    <div class="item-titulo"><span class="tag tag-nt">{"NT Conjunta" if nt["conjunta"] else "Nota Técnica"}</span>
      <strong>{esc(nt["nome"])}</strong></div>
    <p class="assunto">{esc(nt["assunto"])}</p>
    <div class="pills">{pills}</div>
    <div class="links">
      <a class="link-btn" href="{esc(nt["download"])}" target="_blank" rel="noopener">⬇ PDF da NT</a>
      <a class="link-btn secundario" href="{esc(nt["pagina"])}" target="_blank" rel="noopener">Portal da NF-e</a>
    </div>{html_salvar_como(nt.get("salvar_como"))}
  </div>
</article>'''


def html_salvar_como(nome):
    """Nome sugerido para salvar o PDF (NT que vem na próxima atualização), para copiar e colar."""
    if not nome:
        return ""
    return (f'\n    <div class="salvar-como">Salva como: <code>{esc(nome)}</code>'
            f'<button class="btn-copiar no-print" type="button" data-copiar="{esc(nome)}" '
            f'title="Copiar o nome para colar na janela de salvar">Copiar</button></div>')


def html_evento(ev):
    if ev["dias"] < 0:
        quando = f'<span class="pill p-ok">em vigor há {-ev["dias"]} dia(s)</span>'
    elif ev["dias"] == 0:
        quando = '<span class="pill p-aviso">começa hoje</span>'
    else:
        quando = f'<span class="pill p-aviso">faltam {ev["dias"]} dia(s)</span>'
    linhas = []
    docs = []
    for it in ev["itens"]:
        docs.append(doc_base(it["nome"]))
        sit = "s-ok" if it["publicado"] else ("s-erro" if "não" in it["situacao"].lower() else "s-aviso")
        nota = f'<div class="sub-texto">{esc(it["nota"])}</div>' if it["nota"] else ""
        if it["links"]:
            links = "".join(f'<a href="{esc(l["url"])}" target="_blank" rel="noopener">{esc(l["texto"])}</a>'
                            for l in it["links"])
        else:
            links = '<span class="t-aviso">Documentações Técnicas ainda não existem</span>'
        busca = " ".join([it["nome"], it["completo"], it["situacao"], it["nota"],
                          " ".join(l["texto"] for l in it["links"])]).lower()
        linhas.append(f'''
      <tr data-doc="{esc(doc_base(it["nome"]))}" data-busca="{esc(busca)}">
        <td><strong>{esc(it["nome"])}</strong><div class="sub-texto">{esc(it["completo"])}</div></td>
        <td><span class="badge {sit}">{esc(it["situacao"])}</span>{nota}</td>
        <td class="docs">{links}</td>
      </tr>''')
    return f'''
<article class="item item-rtc" data-tipo="rtc" data-docs="{esc("|".join(dict.fromkeys(docs)))}"
         data-busca="{esc((ev["titulo"]).lower())}">
  <div class="item-data">{data_br(ev["data"])}</div>
  <div class="item-corpo">
    <div class="item-titulo"><span class="tag tag-rtc">Cronograma RTC</span>
      <strong>{esc(ev["titulo"])}</strong> {quando}</div>
    <table class="tabela ordenavel">
      <thead><tr>{th("Documento")}{th("Situação")}{th("Documentação técnica")}</tr></thead>
      <tbody>{"".join(linhas)}</tbody>
    </table>
    <div class="links"><a class="link-btn secundario" href="{esc(ev["ancora"])}" target="_blank"
       rel="noopener">Ver esta data na página da Receita Federal</a></div>
  </div>
</article>'''


def html_cronograma(dados):
    ano = dados["ano"]
    nts = dados["nts"]
    eventos = dados["eventos"]
    hoje = datetime.date.fromisoformat(dados["gerado_em"][:10])

    contagem = {"branch": 0, "upstream": 0, "pr": 0, "nao_citada": 0}
    for nt in nts:
        for s in nt["situacoes"]:
            if s["tipo"] in contagem:
                contagem[s["tipo"]] += 1
    proximo = next((e for e in sorted(eventos, key=lambda e: e["data"]) if e["dias"] >= 0), None)
    cards = [
        ("Notas Técnicas (últimos %d meses)" % dados["meses"], str(len(nts)), "info", "Portal Nacional da NF-e"),
        ("Citadas na sua branch", str(contagem["branch"]), "ok", "pelo número da NT nos commits"),
        ("No upstream / em PR", f'{contagem["upstream"]} / {contagem["pr"]}', "aviso", "ainda não na sua branch"),
        ("Não citadas", str(contagem["nao_citada"]), "erro" if contagem["nao_citada"] else "ok",
         "nem em commits nem em PRs"),
    ]
    if proximo:
        cards.append(("Próxima data do cronograma", data_br(proximo["data"]), "aviso",
                      f'faltam {proximo["dias"]} dia(s) — {len(proximo["itens"])} documento(s)'))

    avisos = "".join(f'<div class="status s-aviso">{esc(a)}</div>' for a in dados["avisos"])

    # Linha do tempo do ano atual: NTs + datas do cronograma, por mês (mais antigo em cima)
    blocos = [(nt["data"], 0, nt["numero"], html_nt(nt)) for nt in nts] + \
             [(ev["data"], 1, "", html_evento(ev)) for ev in eventos if int(ev["data"][:4]) <= ano]
    blocos.sort(key=lambda b: b[:3])
    tempo, mes_atual = [], None
    for data, _, _, bloco in blocos:
        mes = data[:7]
        if mes != mes_atual:
            mes_atual = mes
            tempo.append(f'<h3 class="mes" data-mes="{mes}">{MESES[int(mes[5:]) - 1].capitalize()} de {mes[:4]}</h3>')
        tempo.append(bloco)

    futuros, ano_exibido = [], None
    for ev in sorted((e for e in eventos if int(e["data"][:4]) > ano), key=lambda e: e["data"]):
        if ev["data"][:4] != ano_exibido:
            ano_exibido = ev["data"][:4]
            futuros.append(f'<h3 class="mes ano">{ano_exibido}</h3>')
        futuros.append(html_evento(ev))
    if not futuros:
        futuros.append(f'<p class="vazio">Nenhuma data a partir de {ano + 1}.</p>')

    documentos = sorted({doc_base(it["nome"]) for ev in eventos for it in ev["itens"]} | {"NF-e", "NFC-e"},
                        key=str.lower)
    opcoes_doc = "".join(f'<option value="{esc(d)}">{esc(d)}</option>' for d in documentos)

    filtros = f'''
<div class="filtros no-print" id="filtros">
  <input type="search" id="f-busca" placeholder="Buscar (ex.: 2026.008, NFS-e, split payment...)">
  <select id="f-tipo">
    <option value="">NTs e cronograma</option>
    <option value="nt">Só Notas Técnicas</option>
    <option value="rtc">Só cronograma RTC</option>
  </select>
  <select id="f-doc"><option value="">Todos os documentos</option>{opcoes_doc}</select>
  <select id="f-sit">
    <option value="">Todas as situações das NTs</option>
    <option value="nao_citada">NTs não citadas</option>
    <option value="branch">NTs na sua branch</option>
    <option value="upstream">NTs no upstream</option>
    <option value="pr">NTs em Pull Request</option>
    <option value="versao_nova">Portal com versão mais nova</option>
  </select>
  <button class="btn btn-claro" id="f-limpar">Limpar filtros</button>
  <span class="f-contagem" id="f-contagem"></span>
</div>'''

    return f'''
{html_cards(cards)}
{avisos}
{filtros}
{secao_abre("linha-do-tempo", f"Notas Técnicas e cronograma de {ano}")}
<p class="nota">NTs da NF-e/NFC-e com revisão nos últimos {dados["meses"]} meses e datas do cronograma da
Reforma Tributária, da mais antiga para a mais recente. Fontes:
<a href="{esc(dados["nt_url"])}" target="_blank" rel="noopener">Portal Nacional da NF-e</a> e
<a href="{esc(dados["crono_url"])}" target="_blank" rel="noopener">cronograma da Receita Federal</a>.</p>
{"".join(tempo) or '<p class="vazio">Nada para exibir.</p>'}
</section>
{secao_abre("proximas-datas", "Cronograma da Reforma Tributária: próximas datas")}
<p class="nota">Datas a partir de {ano + 1}, separadas por ano. Documentos: {esc(dados["filtro"] or "todos")}.</p>
{"".join(futuros)}
</section>
{secao_abre("observacoes", "Observações")}
<ul class="obs">
  <li>As datas de homologação e produção de cada NT ficam no próprio PDF (seção de cronograma da NT).</li>
  <li>"Não citada" quer dizer que o número da NT não aparece nas mensagens de commit nem nos títulos dos
      Pull Requests abertos; confira o PDF e o código.</li>
  <li>Prazos ("faltam N dias") calculados em {hoje.strftime("%d/%m/%Y")}, data em que este relatório foi gerado.</li>
</ul>
</section>'''


# ----------------------------------------------------------------- página completa
CSS = r"""
:root{--fundo:#f4f6f9;--card:#fff;--texto:#1d2733;--suave:#5b6878;--borda:#dde3ea;--azul:#1f5fbf;
--ok:#1b7f3b;--ok-bg:#e6f4ea;--aviso:#9a6200;--aviso-bg:#fff4dc;--erro:#b3261e;--erro-bg:#fde8e6;
--info:#1f5fbf;--info-bg:#e8f0fc;--cinza:#6b7785}
*{box-sizing:border-box}
body{margin:0;background:var(--fundo);color:var(--texto);font:14px/1.5 -apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,Helvetica,Arial,sans-serif}
a{color:var(--azul);text-decoration:none}a:hover{text-decoration:underline}
.topo{background:linear-gradient(135deg,#17345f,#1f5fbf);color:#fff;padding:22px 0 18px}
.wrap{max-width:1180px;margin:0 auto;padding:0 24px}
.topo h1{margin:0 0 4px;font-size:22px;font-weight:650}
.topo .meta{opacity:.85;font-size:13px}
.barra{position:sticky;top:0;z-index:5;background:rgba(255,255,255,.96);border-bottom:1px solid var(--borda);backdrop-filter:blur(6px)}
.barra .wrap{display:flex;gap:8px;align-items:center;flex-wrap:wrap;padding-top:10px;padding-bottom:10px}
.barra .titulo-barra{font-weight:600;margin-right:auto;color:var(--suave)}
.btn{border:1px solid var(--azul);background:var(--azul);color:#fff;border-radius:6px;padding:7px 12px;font:inherit;font-weight:600;cursor:pointer}
.btn:hover{filter:brightness(1.08)}
.btn-claro{background:#fff;color:var(--azul)}
.btn-sec{background:#fff;color:var(--azul);padding:4px 10px;font-size:12px}
main.wrap{padding-top:20px;padding-bottom:40px}
.resumo{display:grid;grid-template-columns:repeat(auto-fit,minmax(190px,1fr));gap:12px;margin-bottom:18px}
.card-resumo{background:var(--card);border:1px solid var(--borda);border-left:5px solid var(--info);border-radius:8px;padding:12px 14px}
.card-resumo.c-ok{border-left-color:var(--ok)}.card-resumo.c-aviso{border-left-color:#e0a100}.card-resumo.c-erro{border-left-color:var(--erro)}
.cr-rotulo{font-size:12px;color:var(--suave);text-transform:uppercase;letter-spacing:.03em}
.cr-valor{font-size:20px;font-weight:700;margin-top:2px}
.cr-detalhe{font-size:12px;color:var(--suave)}
.andamento{display:flex;gap:12px;align-items:center;background:var(--info-bg);border:1px solid #b9cdf0;color:#173f7a;border-radius:8px;padding:10px 14px;margin-bottom:16px}
.spinner{flex:none;width:18px;height:18px;border:3px solid #b9cdf0;border-top-color:var(--azul);border-radius:50%;animation:gira 1s linear infinite}
@keyframes gira{to{transform:rotate(360deg)}}
.erro-geral{background:var(--erro-bg);color:var(--erro);border:1px solid #f3b8b3;border-radius:8px;padding:10px 14px;margin-bottom:16px;font-weight:600}
.filtros{display:flex;flex-wrap:wrap;gap:8px;align-items:center;background:var(--card);border:1px solid var(--borda);border-radius:8px;padding:10px;margin-bottom:16px}
.filtros input,.filtros select{font:inherit;padding:6px 8px;border:1px solid var(--borda);border-radius:6px;background:#fff}
.filtros input{flex:1 1 260px}
.f-contagem{color:var(--suave);font-size:12px;margin-left:auto}
.sec{background:var(--card);border:1px solid var(--borda);border-radius:10px;padding:16px 20px;margin-bottom:18px}
.sec-head{display:flex;align-items:center;gap:12px;border-bottom:1px solid var(--borda);padding-bottom:8px;margin-bottom:12px}
.sec-head h2{margin:0;font-size:17px;flex:1}
.sub{margin-top:14px}.sub h3{font-size:14px;margin:0 0 8px;color:var(--azul)}
.nota{color:var(--suave);font-size:13px;margin:0 0 12px}
.vazio{color:var(--suave);font-style:italic}
pre.mono,pre.terminal{font:12px/1.45 ui-monospace,SFMono-Regular,Menlo,Consolas,monospace;white-space:pre-wrap;word-break:break-word;margin:6px 0 10px;padding:10px 12px;border-radius:6px}
pre.mono{background:#f7f9fb;border:1px solid var(--borda)}
pre.terminal{background:#111820;color:#d7dde4;max-height:none}
pre.terminal .t-azul{color:#79b0ff}pre.terminal .t-ok{color:#5fd38a}pre.terminal .t-aviso{color:#ffcc55}pre.terminal .t-erro{color:#ff7b72}pre.terminal .t-cinza{color:#8b96a3}pre.terminal a{color:inherit;text-decoration:underline dotted}
.t-azul{color:var(--azul)}.t-ok{color:var(--ok)}.t-aviso{color:var(--aviso)}.t-erro{color:var(--erro)}.t-cinza{color:var(--cinza)}
.status{border-left:4px solid var(--borda);background:#f7f9fb;padding:6px 10px;border-radius:4px;margin:6px 0}
.status .t-ok,.status .t-aviso,.status .t-erro{color:inherit}
.s-ok{border-left-color:var(--ok);background:var(--ok-bg);color:#0f5527}
.s-aviso{border-left-color:#e0a100;background:var(--aviso-bg);color:#6b4500}
.s-erro{border-left-color:var(--erro);background:var(--erro-bg);color:#8a1c16}
.s-azul{border-left-color:var(--info);background:var(--info-bg)}
h3.mes{font-size:13px;text-transform:uppercase;letter-spacing:.05em;color:var(--suave);margin:20px 0 8px;padding-bottom:4px;border-bottom:1px dashed var(--borda)}
h3.mes.ano{font-size:16px;color:var(--azul);letter-spacing:.02em}
.item{display:grid;grid-template-columns:96px 1fr;gap:14px;padding:12px 0;border-bottom:1px solid #eef1f5}
.item:last-child{border-bottom:0}
.item-data{font-weight:700;font-variant-numeric:tabular-nums;color:var(--suave);padding-top:2px}
.item-titulo{display:flex;flex-wrap:wrap;align-items:center;gap:8px;font-size:15px}
.tag{font-size:11px;font-weight:700;text-transform:uppercase;letter-spacing:.04em;border-radius:4px;padding:2px 6px}
.tag-nt{background:#ece8fb;color:#4a32a8}.tag-rtc{background:var(--info-bg);color:var(--info)}
.assunto{margin:4px 0 8px}
.pills{display:flex;flex-wrap:wrap;gap:6px}
.pill{font-size:12px;border-radius:999px;padding:2px 10px;font-weight:600;border:1px solid transparent}
.p-ok{background:var(--ok-bg);color:var(--ok);border-color:#b9e0c5}
.p-aviso{background:var(--aviso-bg);color:var(--aviso);border-color:#f1d79a}
.p-erro{background:var(--erro-bg);color:var(--erro);border-color:#f3b8b3}
.salvar-como{font-size:12px;color:var(--suave);margin-top:8px;display:flex;flex-wrap:wrap;align-items:center;gap:6px}
.salvar-como code{font:12px ui-monospace,SFMono-Regular,Menlo,monospace;color:var(--texto);background:#f3f5f8;border:1px solid var(--borda);border-radius:4px;padding:2px 6px;user-select:all;word-break:break-all}
.btn-copiar{font:inherit;font-size:12px;font-weight:600;color:var(--azul);background:#fff;border:1px solid var(--azul);border-radius:6px;padding:2px 10px;cursor:pointer}
.btn-copiar.copiado{color:var(--ok);border-color:var(--ok)}
.links{display:flex;flex-wrap:wrap;gap:8px;margin-top:10px}
.link-btn{font-size:12px;font-weight:600;border:1px solid var(--azul);border-radius:6px;padding:4px 10px;background:var(--azul);color:#fff}
.link-btn.secundario{background:#fff;color:var(--azul)}
.link-btn:hover{text-decoration:none;filter:brightness(1.08)}
.tabela{width:100%;border-collapse:collapse;margin-top:10px;font-size:13px}
.tabela th{text-align:left;font-size:12px;color:var(--suave);font-weight:600;background:#f7f9fb;border-bottom:1px solid var(--borda);padding:6px 8px}
.tabela td{border-bottom:1px solid #eef1f5;padding:7px 8px;vertical-align:top}
.tabela td.docs a{display:block}
.tabela.lista{font-size:12px}.tabela.lista td{padding:4px 8px}
.tabela td.nw{white-space:nowrap;font-variant-numeric:tabular-nums}
th.ord{cursor:pointer;user-select:none;white-space:nowrap}
th.ord:hover,th.ord:focus{color:var(--azul);outline:none;background:#eef3fb}
th.ord::after{content:"↕";margin-left:5px;opacity:.35;font-size:11px}
th.ord[data-ordem="asc"]::after{content:"▲";opacity:1;color:var(--azul)}
th.ord[data-ordem="desc"]::after{content:"▼";opacity:1;color:var(--azul)}
th.ord[data-ordem]{color:var(--azul)}
.tabela.lista td.nw:first-child a{font-family:ui-monospace,SFMono-Regular,Menlo,monospace}
.sub-texto{font-size:12px;color:var(--suave)}
.badge{display:inline-block;font-size:12px;font-weight:600;border-radius:4px;padding:1px 8px;border-left:0}
.obs{margin:0;padding-left:20px;color:var(--suave)}
details summary{cursor:pointer;color:var(--azul);font-weight:600}
.rodape{color:var(--suave);font-size:12px;text-align:center;margin-top:10px}
[hidden]{display:none!important}
@media (max-width:700px){.item{grid-template-columns:1fr;gap:4px}}
@page{size:A4;margin:14mm 12mm}
@media print{
  body{background:#fff;font-size:11.5px}
  .no-print,.barra{display:none!important}
  .topo{background:#fff;color:var(--texto);padding:0 0 8px;border-bottom:2px solid var(--azul)}
  .topo .meta{opacity:1;color:var(--suave)}
  .wrap{max-width:none;padding:0}
  main.wrap{padding-top:10px}
  .sec{border:0;padding:0;margin:0 0 14px;border-radius:0}
  .sec-terminal{display:none}
  body.so-secao .sec,body.so-secao .resumo,body.so-secao .status-geral{display:none}
  body.so-secao .sec.alvo{display:block}
  .item,.card-resumo,.status,tr{break-inside:avoid}
  h2,h3{break-after:avoid}
  details>*{display:block}
  pre.terminal{background:#fff;color:#000;border:1px solid #ccc}
  pre.terminal .t-azul{color:#1f5fbf}pre.terminal .t-ok{color:#1b7f3b}pre.terminal .t-aviso{color:#9a6200}pre.terminal .t-erro{color:#b3261e}
  .resumo{grid-template-columns:repeat(3,1fr)}
  th.ord::after{content:none}th.ord[data-ordem="asc"]::after{content:" ▲"}th.ord[data-ordem="desc"]::after{content:" ▼"}
  *{-webkit-print-color-adjust:exact;print-color-adjust:exact}
}
"""

JS = r"""
(function(){
  const tituloOriginal = document.title;
  const restaurar = [];
  function aoTerminarImpressao(fn){ restaurar.push(fn); }
  window.addEventListener('afterprint', () => { while (restaurar.length) restaurar.pop()(); });
  function imprimir(titulo){ if (titulo) { document.title = titulo; aoTerminarImpressao(() => document.title = tituloOriginal); } window.print(); }

  // --- filtros (só no modo cronograma) ---
  const $ = id => document.getElementById(id);
  const busca = $('f-busca'), tipo = $('f-tipo'), doc = $('f-doc'), sit = $('f-sit');
  function aplicar(){
    if (!busca) return;
    const q = busca.value.trim().toLowerCase(), t = tipo.value, d = doc.value, s = sit.value;
    let visiveis = 0, total = 0;
    document.querySelectorAll('.item').forEach(el => {
      total++;
      let ok = !t || el.dataset.tipo === t;
      if (ok && s) ok = el.dataset.tipo === 'nt' && el.dataset.situacoes.split(' ').includes(s);
      if (el.dataset.tipo === 'rtc') {
        let linhas = 0;
        el.querySelectorAll('tbody tr').forEach(tr => {
          const vis = ok && (!d || tr.dataset.doc === d) &&
                      (!q || tr.dataset.busca.includes(q) || el.dataset.busca.includes(q));
          tr.hidden = !vis; if (vis) linhas++;
        });
        ok = ok && linhas > 0;
      } else if (ok) {
        ok = (!d || el.dataset.docs.split('|').includes(d)) && (!q || el.dataset.busca.includes(q));
      }
      el.hidden = !ok; if (ok) visiveis++;
    });
    // esconde os títulos de mês/ano sem itens visíveis
    document.querySelectorAll('h3.mes').forEach(h => {
      let n = h.nextElementSibling, algum = false;
      while (n && !n.matches('h3.mes')) { if (n.matches('.item') && !n.hidden) algum = true; n = n.nextElementSibling; }
      h.hidden = !algum;
    });
    $('f-contagem').textContent = (q || t || d || s) ? `${visiveis} de ${total} itens` : `${total} itens`;
  }
  function limpar(){ if (!busca) return; busca.value = ''; tipo.value = ''; doc.value = ''; sit.value = ''; aplicar(); }
  function estado(){ return busca ? [busca.value, tipo.value, doc.value, sit.value] : null; }
  function voltar(e){ if (!e) return; [busca.value, tipo.value, doc.value, sit.value] = e; aplicar(); }
  if (busca) {
    [busca, tipo, doc, sit].forEach(el => el.addEventListener('input', aplicar));
    $('f-limpar').addEventListener('click', limpar);
    aplicar();
  }

  // --- ordenação das tabelas: clique (ou Enter) no cabeçalho alterna crescente/decrescente ---
  const colador = new Intl.Collator('pt-BR', {numeric: true, sensitivity: 'base'});
  function valor(tr, i){
    const c = tr.children[i];
    return c ? (c.dataset.v !== undefined ? c.dataset.v : c.textContent.trim()) : '';
  }
  function ordenar(th){
    const tabela = th.closest('table'), corpo = tabela.tBodies[0];
    const i = Array.from(th.parentNode.children).indexOf(th);
    const ordem = th.dataset.ordem === 'asc' ? 'desc' : 'asc', sinal = ordem === 'asc' ? 1 : -1;
    const numero = th.dataset.tipo === 'numero';
    const linhas = Array.from(corpo.rows).map((tr, pos) => ({tr, pos, v: valor(tr, i)}));
    linhas.sort((a, b) => {
      // vazios (ex.: commit sem PR) ficam sempre no fim
      if (!a.v || !b.v) return (!a.v) - (!b.v) || a.pos - b.pos;
      const r = numero ? (parseFloat(a.v) - parseFloat(b.v)) : colador.compare(a.v, b.v);
      return r * sinal || a.pos - b.pos;
    });
    linhas.forEach(l => corpo.appendChild(l.tr));
    th.parentNode.querySelectorAll('th.ord').forEach(o => { delete o.dataset.ordem; o.removeAttribute('aria-sort'); });
    th.dataset.ordem = ordem;
    th.setAttribute('aria-sort', ordem === 'asc' ? 'ascending' : 'descending');
  }
  document.querySelectorAll('table.ordenavel th.ord').forEach(th => {
    th.addEventListener('click', () => ordenar(th));
    th.addEventListener('keydown', e => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); ordenar(th); } });
  });

  // --- "Copiar" do nome sugerido para salvar o PDF da NT ---
  function copiarAntigo(texto){
    const t = document.createElement('textarea');
    t.value = texto; t.style.position = 'fixed'; t.style.opacity = '0';
    document.body.appendChild(t); t.select();
    let ok = false;
    try { ok = document.execCommand('copy'); } catch (e) {} finally { t.remove(); }
    return ok;
  }
  function copiar(texto){
    // API moderna; se o navegador negar, tenta o método antigo
    const api = navigator.clipboard && navigator.clipboard.writeText
      ? navigator.clipboard.writeText(texto).then(() => true, () => copiarAntigo(texto))
      : Promise.resolve(copiarAntigo(texto));
    return api;
  }
  document.querySelectorAll('[data-copiar]').forEach(bt => bt.addEventListener('click', () => {
    copiar(bt.dataset.copiar).then(ok => {
      if (!ok) {
        // Sem acesso à área de transferência: deixa o nome selecionado para copiar com Cmd+C
        const code = bt.parentNode.querySelector('code'), r = document.createRange();
        r.selectNodeContents(code);
        const sel = window.getSelection(); sel.removeAllRanges(); sel.addRange(r);
      }
      bt.textContent = ok ? '✔ Copiado' : 'Selecionado: use ⌘C'; bt.classList.add('copiado');
      setTimeout(() => { bt.textContent = 'Copiar'; bt.classList.remove('copiado'); }, 2500);
    });
  }));

  // --- exportação para PDF (impressão do navegador -> "Salvar como PDF") ---
  const btTudo = $('pdf-tudo'), btFiltro = $('pdf-filtro');
  if (btTudo) btTudo.addEventListener('click', () => {
    const e = estado(); limpar(); aoTerminarImpressao(() => voltar(e));
    imprimir(tituloOriginal + ' (completo)');
  });
  if (btFiltro) btFiltro.addEventListener('click', () => imprimir(tituloOriginal + ' (filtrado)'));
  document.querySelectorAll('[data-pdf-secao]').forEach(bt => bt.addEventListener('click', () => {
    const sec = document.getElementById(bt.dataset.pdfSecao);
    const det = sec.querySelector('details'), aberto = det && det.open;
    if (det) det.open = true;
    document.body.classList.add('so-secao'); sec.classList.add('alvo');
    aoTerminarImpressao(() => { document.body.classList.remove('so-secao'); sec.classList.remove('alvo'); if (det) det.open = aberto; });
    imprimir(tituloOriginal + ' - ' + sec.querySelector('h2').textContent.trim());
  }));
})();
"""


def js_atualizacao(estado_js, estado_id, em_andamento):
    """Atualização automática da aba aberta durante a execução.

    Páginas abertas como arquivo (file://) não podem consultar outros arquivos com fetch, mas
    podem carregar um <script src>. O script grava, depois de cada geração do HTML, o arquivo
    de estado com a versão atual; enquanto a execução está em andamento, a página carrega esse
    arquivo a cada 2 s e recarrega quando a versão muda. A rolagem é guardada e restaurada.
    """
    restaurar = """
  try {
    const y = sessionStorage.getItem('relatorio-rolagem');
    if (y !== null) { sessionStorage.removeItem('relatorio-rolagem'); window.scrollTo(0, parseInt(y, 10)); }
  } catch (e) {}"""
    if not (em_andamento and estado_js and estado_id):
        return "(function(){" + restaurar + "})();"
    return "(function(){" + restaurar + f"""
  const ARQUIVO = {json.dumps(estado_js)}, ATUAL = {json.dumps(estado_id)};
  function verificar() {{
    const s = document.createElement('script');
    s.src = ARQUIVO + '?t=' + Date.now();
    s.onload = () => {{
      s.remove();
      if (window.__relatorioEstado && window.__relatorioEstado !== ATUAL) {{
        try {{ sessionStorage.setItem('relatorio-rolagem', String(window.scrollY)); }} catch (e) {{}}
        location.reload();
      }} else setTimeout(verificar, 2000);
    }};
    s.onerror = () => {{ s.remove(); setTimeout(verificar, 2000); }};
    document.head.appendChild(s);
  }}
  setTimeout(verificar, 2000);
}})();"""


def git(*args):
    try:
        return subprocess.run(["git", *args], capture_output=True, text=True, check=True).stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        return ""


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--modo", default="sincronizacao")
    ap.add_argument("--log", required=True)
    ap.add_argument("--json", default="")
    ap.add_argument("--saida", required=True)
    ap.add_argument("--codigo-saida", type=int, default=0)
    ap.add_argument("--em-andamento", action="store_true",
                    help="relatório parcial (o script está esperando uma resposta no terminal)")
    ap.add_argument("--estado-js", default="", help="arquivo de estado, na mesma pasta do HTML")
    ap.add_argument("--estado-id", default="", help="versão deste relatório (muda a cada geração)")
    a = ap.parse_args()

    linhas = ler_log(a.log)
    dados = None
    if a.modo == "cronograma" and a.json and os.path.exists(a.json):
        try:
            with open(a.json, encoding="utf-8") as f:
                dados = json.load(f)
        except (OSError, ValueError):
            dados = None

    agora = datetime.datetime.now()
    branch = git("rev-parse", "--abbrev-ref", "HEAD")
    if a.modo == "cronograma":
        titulo = "Cronograma da Reforma Tributária e Notas Técnicas"
        if dados:
            conteudo = html_cronograma(dados)
        else:
            conteudo = ('<div class="status s-aviso">Os dados estruturados do cronograma não foram gerados; '
                        'abaixo, a saída do terminal organizada por seção.</div>'
                        + html_secoes_log(linhas, "secao"))
        botao_filtro = '<button class="btn btn-claro" id="pdf-filtro" title="Exporta só o que está visível com os filtros atuais">⬇ PDF do filtro atual</button>' if dados else ""
    else:
        titulo = "Sincronização do fork Fincatto NF-e"
        conteudo = html_cards(resumo_sincronizacao(linhas)) + html_secoes_log(linhas, "secao")
        botao_filtro = ""

    erro = ""
    if a.codigo_saida != 0:
        erro = (f'<div class="erro-geral status-geral">A execução terminou com erro (código {a.codigo_saida}). '
                f'Veja a saída completa do terminal no fim da página.</div>')

    andamento = ""
    if a.em_andamento:
        andamento = ('<div class="andamento no-print"><span class="spinner"></span><div><strong>Execução em '
                     'andamento:</strong> o script está aguardando sua resposta no terminal. Esta página '
                     'mostra o que foi levantado até agora e se atualiza sozinha a cada etapa e ao final '
                     '(a posição da rolagem é mantida).</div></div>')

    titulo_doc = f"{titulo} - {agora.strftime('%d-%m-%Y %H%M')}"
    comando = "./aplicar_patches_git_nfe.sh" + (" --cronograma" if a.modo == "cronograma" else "")
    pagina = f"""<!DOCTYPE html>
<html lang="pt-BR">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{esc(titulo_doc)}</title>
<style>{CSS}</style>
</head>
<body>
<header class="topo"><div class="wrap">
  <h1>{esc(titulo)}</h1>
  <div class="meta">Gerado em {agora.strftime('%d/%m/%Y às %H:%M')} · <code>{esc(comando)}</code>
  {f'· branch <strong>{esc(branch)}</strong>' if branch else ''} · {esc(os.path.basename(os.getcwd()))}</div>
</div></header>
<div class="barra no-print"><div class="wrap">
  <span class="titulo-barra">Exportar</span>
  <button class="btn" id="pdf-tudo" title="Exporta o relatório inteiro (sem a saída do terminal)">⬇ PDF completo</button>
  {botao_filtro}
  <span class="sub-texto">No diálogo de impressão, escolha <strong>Salvar como PDF</strong>.</span>
</div></div>
<main class="wrap">
{andamento}
{erro}
{conteudo}
{html_terminal(linhas)}
<p class="rodape">Relatório gerado por aplicar_patches_git_nfe.sh · {esc(os.path.abspath(a.saida))}</p>
</main>
<script>{JS}</script>
<script>{js_atualizacao(a.estado_js, a.estado_id, a.em_andamento)}</script>
</body>
</html>
"""
    with open(a.saida, "w", encoding="utf-8") as f:
        f.write(pagina)


if __name__ == "__main__":
    main()
