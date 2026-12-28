#!/bin/bash
#
# Script para verificar a sincronização do fork 'nfe-fincatto-fork' com o
# repositório original 'fincatto/nfe' e automatizar a atualização de versão:
#
# 1. Detecta a última versão publicada pela Fincatto (tags do upstream).
#    - Lista os commits entre a versão local e a última versão publicada
#      (é exatamente o que entra no merge; commits automáticos de release
#      do maven-release-plugin são ocultados).
#    - Lista também, apenas para informação, os commits que já estão no
#      upstream/master mas ainda NÃO saíram em nenhuma versão publicada
#      (por isso o GitHub pode mostrar PRs mais novos que a última tag).
#      Esses commits não entram no merge; virão na próxima versão.
#      O script recomenda aguardar a versão publicada e mostra como
#      antecipá-los com 'git cherry-pick' em caso de prazo legal, explicando
#      por que não é o ideal (commit duplicado -> conflitos no próximo merge,
#      código ainda sem release oficial, versão do pom.xml que não
#      corresponde ao código real).
#    - Mostra a quantidade e a lista de Pull Requests abertos no repositório
#      original (API pública do GitHub via curl + jq, sem login). São propostas
#      ainda em análise: não estão nem no master e podem mudar ou ser recusadas.
#      Sem conexão ou com limite da API atingido, apenas avisa e segue.
# 2. Se houver versão nova, pergunta se deseja atualizar. Ao confirmar:
#    - Cria a branch nfe_XXXX (ex: 5.0.64 -> nfe_5064) a partir da branch atual.
#    - Faz o merge da tag da nova versão.
#    - Resolve automaticamente os conflitos conhecidos:
#        * arquivos de teste removidos no fork -> mantém removidos;
#        * pom.xml -> aceita o do upstream e reaplica os patches locais
#          (java.version e xmlsec, configuráveis abaixo).
#    - Antes de concluir o merge (com ou sem conflito), aplica os padrões do fork,
#      no mesmo commit do merge:
#        * remove src/test, inclusive os testes NOVOS do upstream (o fork não
#          mantém testes);
#        * reaplica java.version e xmlsec no pom.xml, mesmo quando o pom.xml
#          mesclou sem conflito.
#      Código do upstream que use recursos do Java 9+ não é adaptado sozinho: o
#      'mvn clean install' (com --release 8) aponta os pontos a ajustar.
#    - Oferece o push da branch (substitui o botão 'Sync Fork' do GitHub).
#    - Logo depois do 's', pergunta quais projetos consumidores da biblioteca
#      devem ir para a nova versão. Os projetos são descobertos sozinhos: todo
#      repositório git na mesma pasta do fork (a pasta-pai dele, seja qual for
#      o nome e o sistema operacional) cujo pom.xml dependa de
#      com.github.wmixvideo:nfe (ou com.github.fincatto:nfe):
#        * o menu mostra cada projeto com a branch atual e a versão em uso;
#          aceita um número, vários (ex.: 1,4), T = todos ou 0/Enter = nenhum;
#        * projetos em versão principal mais antiga (ex.: 4.x quando a nova é 5.x)
#          aparecem com aviso e não entram no T: só se escolhidos pelo número;
#        * depois do merge do fork (e só se ele der certo), em cada projeto
#          escolhido cria (ou muda para) a mesma branch nfe_XXXX, a partir da
#          branch atual DAQUELE projeto, e atualiza a versão no pom.xml, seja na
#          propriedade (ex.: <nfe.version>) ou direto no <version> da
#          dependência (sem commit);
#        * ao final, avisa quais projetos ficaram sem preparar.
#    - Se o fork já está na última versão (ex.: o merge teve conflito e foi
#      concluído à mão com 'git commit'), mas algum projeto consumidor ainda usa
#      uma versão anterior, lista esses projetos e mostra direto o mesmo menu
#      de seleção (projetos já na versão do fork aparecem com ✔ e não entram no T).
# 3. Verifica java/xmlsec no pom.xml e o status de sincronização das branches.
#
# Antes de rodar: deixe cada projeto consumidor na branch base correta, pois a
# branch nfe_XXXX nasce da branch atual de cada repositório (fork incluído).
# Para procurar os projetos em outra pasta: PROJETOS_BASE_DIR=/outra/pasta ./aplicar_patches_git_nfe.sh
#
# Passos que continuam manuais: compilar o fork e os projetos consumidores na
# IDE, testar a emissão das NF-es e fazer commit/push nos projetos consumidores.
#
# 4. Só com --cronograma (não roda na execução normal): mostra as Notas Técnicas
#    da NF-e publicadas no Portal Nacional da NF-e (nome, data, assunto e link do
#    PDF), indicando se cada NT já está na sua branch, no upstream ou em Pull
#    Request aberto, e o cronograma da Reforma Tributária (próximas datas da
#    página da Receita Federal, todos os documentos).
#
# 5. Nos dois modos (com ou sem --cronograma), compara a versão da branch atual com a da
#    branch anterior (penúltima nfe_XXXX, ex.: nfe_5040 -> nfe_5115) e, se a Fincatto já
#    publicou versão mais nova, a da branch atual com essa última versão (ver
#    diferencas_versoes_nfe.py): commits/PRs por área, Notas Técnicas novas ou atualizadas
#    (versão anterior substituída), pacotes de schemas (XSD) substituídos, dependências
#    alteradas e possíveis quebras de compatibilidade (classes e métodos públicos
#    removidos ou alterados). No relatório HTML vira uma seção própria, com tabelas.
#
#    Também nos dois modos: versões do Java (ver java_servidores.py). Diz se o upstream
#    mudou o java.version e, para cada servidor em SERVIDORES_JAVA_DIRS (disco C: montado),
#    os Java instalados, o Java usado de fato por cada Tomcat e GlassFish e as aplicações
#    com a biblioteca em cada um, avisando quando precisa atualizar: abaixo do mínimo da
#    biblioteca (LOCAL_JAVA_VERSION), mais antigo que o desta máquina ou com versão mais
#    nova publicada do Amazon Corretto.
#
#    E o Maven (ver maven_projetos.py): versão desta máquina (e o Java que ela usa) contra a
#    última publicada; Maven mínimo da branch anterior, da atual e da próxima atualização
#    (última versão da Fincatto), dizendo se o Maven desta máquina vai precisar ser
#    atualizado; plugins da biblioteca e o que mudou entre as versões; e, em cada projeto
#    que usa a biblioteca (e seus módulos), o Java de compilação, a versão da biblioteca e
#    se ela está no ~/.m2 compilada para um Java compatível, o Maven Wrapper e os plugins,
#    avisando o que impede a compilação.
#
#    Toda atualização sugerida vem com o link de download: Amazon Corretto (instalador para
#    esta máquina e .msi para os servidores Windows), Maven (.zip/.tar.gz), plugins e
#    dependências (página no Maven Central) e a versão nova da biblioteca (notas no GitHub).
#
#    E os layouts do DANFE NF-e (ver danfe_layouts_nfe.py): procura os danfe*.jrxml/danfe*.jasper
#    em cada projeto de PROJETOS_BASE_DIR e mostra, por arquivo, os campos exigidos pelas Notas
#    Técnicas de DANFE que ainda faltam no jrxml, as regras de cálculo a conferir e se o .jasper
#    corresponde ao jrxml. NT de DANFE nova no portal aparece como "mapear campos" até ser
#    incluída em REGRAS, no danfe_layouts_nfe.py. Essa parte é só leitura: os .jrxml/.jasper só
#    são alterados depois do "S" em "Deseja criar a branch...?", nos projetos selecionados e já na
#    branch nova de cada um (troca pelo modelo de danfe_modelo_nfe/, sem commit). Layout
#    personalizado ou com alterações pendentes não é trocado. Com --cronograma, nada é alterado.
#
#    E o que ajustar no banco (ver banco_dados_nfe.py): o XML da NF-e é montado no pacote Oracle
#    descrito em BANCO_CONFIG (arquivo local, fora do git). Lista os campos a incluir ou revisar por Nota Técnica, as tags novas
#    do schema entre as versões e as consultas SQL para localizar o código. Só orientação: o script
#    não acessa o banco. A coluna "No XML de exemplo" vem da NF-e mais recente de pasta_xml.
#
# 6. Gera um relatório HTML com tudo o que foi exibido e abre no navegador, com
#    botões para exportar em PDF (ver relatorio_html_nfe.py). Abre já antes da primeira
#    pergunta (ex.: "Deseja criar a branch...?") com o que foi levantado até ali, e a
#    aba se atualiza sozinha a cada pergunta e no fim da execução.
#    Os relatórios ficam em RELATORIO_DIR (ignorado pelo git).
#
# Funciona no macOS, no Linux e no Windows pelo Git Bash (ou WSL). Requer git, curl
# e jq; python 3.8+ para o cronograma e o relatório HTML (python3, python ou py).
#
# Uso: ./aplicar_patches_git_nfe.sh                (em terminal interativo, na raiz do fork)
#      ./aplicar_patches_git_nfe.sh --cronograma   (só o cronograma e as Notas Técnicas)
#      Acrescente --sem-relatorio para não gerar nem abrir o relatório HTML.
#

set -e

# --- Configurações ---
UPSTREAM_REPO_URL="https://github.com/fincatto/nfe.git"
UPSTREAM_REMOTE="upstream"
UPSTREAM_BRANCH="master"

# Patches locais que são reaplicados no pom.xml após o merge de uma nova versão
# Java 8 escrito como "8": desde a 5.1.15 o pom usa <release>${java.version}</release>,
# e o javac --release não aceita "1.8" (o "8" também serve para <source>/<target>).
LOCAL_JAVA_VERSION="8"
LOCAL_XMLSEC_VERSION="3.0.6"

# Projetos consumidores da biblioteca (recebem branch nova e a versão nova no pom.xml).
# Vazia = descobre sozinho: repositórios git dentro de PROJETOS_BASE_DIR que dependem da
# biblioteca. Preencha só para fixar a lista (caminhos completos), ignorando a busca.
PROJETOS_DIRS=()
SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
# Raiz do fork: o repositório git de onde o script é executado (o script pode ficar em outra pasta)
FORK_DIR="$(git rev-parse --show-toplevel 2> /dev/null)" || FORK_DIR=""
FORK_DIR="$(cd "${FORK_DIR:-.}" && pwd)"
# Pasta onde procurar os projetos: por padrão, a pasta onde está o fork (a pasta-pai dele)
PROJETOS_BASE_DIR="${PROJETOS_BASE_DIR:-$(dirname "${FORK_DIR}")}"
NFE_GROUP_IDS="com.github.wmixvideo com.github.fincatto"   # groupId da dependência (artifactId: nfe)
# Biblioteca deste script: o fork (pasta de onde o script é executado) precisa ter este artifactId
# no pom.xml. Evita rodar o script da NF-e no fork da NFS-e (e vice-versa) quando os dois ficam juntos.
BIBLIOTECA_ARTEFATO="nfe"
BIBLIOTECA_NOME="Fincatto NF-e"   # nos textos (ex.: "Projetos que possuem a lib ...")
UPSTREAM_NOME="Fincatto"

# Cronograma da Reforma Tributária e Notas Técnicas (ver show_cronograma_nts).
# Só é exibido com: ./aplicar_patches_git_nfe.sh --cronograma
CRONOGRAMA_URL="https://www.gov.br/receitafederal/pt-br/acesso-a-informacao/acoes-e-programas/reforma-tributaria-do-consumo/orientacoes-da-reforma-tributaria/cronograma"
CRONOGRAMA_FILTRO=''                         # documentos exibidos (regex, ex.: 'NF-e|NFS-e'); vazio = todos
CRONOGRAMA_DIAS_ANTERIORES=365               # mostra também datas que entraram em vigor há até N dias (mesma janela das NTs)
NT_PORTAL_URL="https://www.nfe.fazenda.gov.br/portal/listaConteudo.aspx?tipoConteudo=04BIflQt1aY="
NT_MESES=12                                  # Notas Técnicas publicadas nos últimos N meses

# Arquivos auxiliares, na mesma pasta deste script: os terminados em _nfe.py são só deste script;
# java_servidores.py e maven_projetos.py são compartilhados com o aplicar_patches_git_nfse.sh (os dois
# scripts podem ficar na mesma pasta).
# Relatório HTML da execução (ver start_relatorio/mostrar_relatorio_parcial/finish_relatorio)
RELATORIO_DIR="${SCRIPT_DIR}/relatorios"
RELATORIO_GERADOR="${SCRIPT_DIR}/relatorio_html_nfe.py"
DIFERENCAS_GERADOR="${SCRIPT_DIR}/diferencas_versoes_nfe.py"   # diferenças entre versões (show_diferencas_versoes)

# Servidores cujo Java é verificado (show_java_servidores): raiz do disco C: de cada um, montada
# como pasta de rede. macOS: /Volumes/IP (Finder > Ir > Conectar ao servidor: smb://IP/c$);
# Windows/Git Bash: //IP/c$. Servidor não montado só gera aviso. Vazia = não verifica.
SERVIDORES_JAVA_DIRS=(
    "/Volumes/186.250.136.210"
    "/Volumes/186.250.136.212"
    "/Volumes/186.250.136.213"
)
JAVA_GERADOR="${SCRIPT_DIR}/java_servidores.py"
MAVEN_GERADOR="${SCRIPT_DIR}/maven_projetos.py"   # Maven da máquina, da biblioteca e dos projetos (show_maven_projetos)
DANFE_GERADOR="${SCRIPT_DIR}/danfe_layouts_nfe.py"   # layouts do DANFE dos projetos x NTs (show_danfe_layouts)
BANCO_GERADOR="${SCRIPT_DIR}/banco_dados_nfe.py"      # o que ajustar no banco (show_banco_dados)
# Dados internos do banco (owner, pacote, código a incluir, pasta de XMLs). Fica FORA do git: os forks são públicos
BANCO_CONFIG="${BANCO_CONFIG:-${PROJETOS_BASE_DIR}/banco_dados_nfe_local.json}"
RELATORIO_ABRIR="${RELATORIO_ABRIR:-1}"         # 1 = abre o relatório no navegador

# Preenchido durante a execução com os projetos efetivamente preparados
PROJETOS_PREPARADOS=()
PROJETOS_SELECIONADOS=()
PROJ_DIR=()
TAB=$'\t'

# --- Cores para o output ---
COLOR_GREEN='\033[0;32m'
COLOR_YELLOW='\033[1;33m'
COLOR_RED='\033[0;31m'
COLOR_BLUE='\033[0;34m'
COLOR_RESET='\033[0m'

# --- Portabilidade (macOS, Linux e Windows/Git Bash) ---
# Python 3.8+: no Windows costuma ser 'python' ou 'py -3' (o 'python3' pode ser só o atalho da Microsoft Store)
PYTHON_CMD=()
for CANDIDATO in "python3" "python" "py -3"; do
    # shellcheck disable=SC2086
    if command -v ${CANDIDATO%% *} > /dev/null 2>&1 \
        && ${CANDIDATO} -c 'import sys; sys.exit(sys.version_info < (3, 8))' > /dev/null 2>&1; then
        read -r -a PYTHON_CMD <<< "${CANDIDATO}"
        break
    fi
done
unset CANDIDATO
export PYTHONUTF8=1 PYTHONIOENCODING=utf-8   # acentos e emojis também no console do Windows

tem_python() { [[ ${#PYTHON_CMD[@]} -gt 0 ]]; }
rodar_python() { "${PYTHON_CMD[@]}" "$@"; }

# Edita um arquivo com sed sem 'sed -i' (que tem sintaxe diferente no macOS e no Linux/Git Bash).
# Uso: sed_arquivo ARQUIVO EXPRESSÃO_SED
sed_arquivo() {
    local ARQ="$1" TMP_ARQ="${1}.tmp.$$" RC=0
    LC_ALL=C sed -E "$2" "${ARQ}" > "${TMP_ARQ}" && cat "${TMP_ARQ}" > "${ARQ}" || RC=1
    rm -f "${TMP_ARQ}"
    return ${RC}
}

# Abre um arquivo no programa padrão do sistema (o navegador, no caso do relatório)
abrir_arquivo() {
    case "$(uname -s)" in
        Darwin) open "$1" ;;
        MINGW* | MSYS* | CYGWIN*)
            if command -v cygpath > /dev/null 2>&1; then
                cmd.exe //c start "" "$(cygpath -w "$1")" > /dev/null 2>&1
            else
                cmd.exe //c start "" "$1" > /dev/null 2>&1
            fi ;;
        *) if command -v xdg-open > /dev/null 2>&1; then xdg-open "$1" > /dev/null 2>&1 & fi ;;
    esac
}

# --- Funções auxiliares ---
start_relatorio() {
    # Copia tudo o que aparece no terminal (stdout e stderr) para um log, que vira o
    # relatório HTML. As perguntas (read -p) continuam aparecendo normalmente.
    tem_python && [[ -f "${RELATORIO_GERADOR}" ]] || return 0
    RELATORIO_TMP=$(mktemp -d)
    RELATORIO_LOG="${RELATORIO_TMP}/saida.log"
    RELATORIO_JSON="${RELATORIO_TMP}/cronograma.json"
    RELATORIO_DIFERENCAS="${RELATORIO_TMP}/diferencas.json"
    RELATORIO_JAVA="${RELATORIO_TMP}/java.json"
    RELATORIO_MAVEN="${RELATORIO_TMP}/maven.json"
    RELATORIO_DANFE="${RELATORIO_TMP}/danfe.json"
    RELATORIO_BANCO="${RELATORIO_TMP}/banco.json"
    mkdir -p "${RELATORIO_DIR}"
    # Mesmo arquivo do início ao fim: a aba aberta antes das perguntas se atualiza sozinha
    RELATORIO_ARQUIVO="${RELATORIO_DIR}/relatorio_${MODO}_$(date +%Y%m%d_%H%M%S).html"
    # Arquivo de estado que a página consulta para saber que o relatório mudou (ver relatorio_html_nfe.py)
    RELATORIO_ESTADO="${RELATORIO_DIR}/.$(basename "${RELATORIO_ARQUIVO}" .html).estado.js"
    RELATORIO_VERSAO=0
    RELATORIO_ABERTO=0
    # Apaga estados de execuções anteriores (de mais de um dia)
    find "${RELATORIO_DIR}" -maxdepth 1 -name '.relatorio_*.estado.js' -mtime +0 -delete 2> /dev/null || true
    # Sem fifo (pode faltar em alguns Git Bash no Windows): segue sem o relatório HTML
    if ! mkfifo "${RELATORIO_TMP}/fifo" 2> /dev/null; then
        echo -e "${COLOR_YELLOW}(Relatório HTML indisponível neste terminal: sem suporte a mkfifo.)${COLOR_RESET}"
        rm -rf "${RELATORIO_TMP}"
        unset RELATORIO_LOG
        return 0
    fi
    tee "${RELATORIO_LOG}" < "${RELATORIO_TMP}/fifo" &
    RELATORIO_TEE_PID=$!
    exec 3>&1 4>&2 > "${RELATORIO_TMP}/fifo" 2>&1
    trap finish_relatorio EXIT
}

# Gera (ou regera) o relatório HTML com o que já apareceu no terminal.
# $1 = andamento (antes de uma pergunta) | final (fim da execução); $2 = código de saída.
gerar_relatorio() {
    local FASE="$1" RC="${2:-0}"
    RELATORIO_VERSAO=$((RELATORIO_VERSAO + 1))
    local ID="${RELATORIO_VERSAO}-${FASE}"
    local OPCOES=()
    [[ "${FASE}" == "andamento" ]] && OPCOES+=(--em-andamento)
    rodar_python "${RELATORIO_GERADOR}" --modo "${MODO}" --log "${RELATORIO_LOG}" \
        --json "${RELATORIO_JSON}" --diferencas "${RELATORIO_DIFERENCAS}" --java "${RELATORIO_JAVA}" --maven "${RELATORIO_MAVEN}" --danfe "${RELATORIO_DANFE}" --banco "${RELATORIO_BANCO}" --saida "${RELATORIO_ARQUIVO}" --codigo-saida "${RC}" \
        --estado-js "$(basename "${RELATORIO_ESTADO}")" --estado-id "${ID}" ${OPCOES[@]+"${OPCOES[@]}"} || return 1
    # Só depois do HTML pronto: a página aberta vê o estado novo e recarrega
    echo "window.__relatorioEstado = \"${ID}\";" > "${RELATORIO_ESTADO}"
}

abrir_relatorio() {
    [[ "${RELATORIO_ABRIR}" == "1" && "${RELATORIO_ABERTO}" == "0" ]] || return 0
    RELATORIO_ABERTO=1
    abrir_arquivo "${RELATORIO_ARQUIVO}" || true
}

# Chamada antes de cada pergunta no terminal: mostra no navegador o que já foi
# levantado, para consultar antes de responder. Na primeira vez abre o navegador;
# nas seguintes, a aba aberta se atualiza sozinha.
mostrar_relatorio_parcial() {
    [[ -n "${RELATORIO_LOG:-}" ]] || return 0
    sleep 0.3   # deixa o tee terminar de gravar o que acabou de ser exibido
    if gerar_relatorio andamento > /dev/null 2>&1; then
        if [[ "${RELATORIO_ABERTO}" == "0" && "${RELATORIO_ABRIR}" == "1" ]]; then
            echo -e "  ${COLOR_BLUE}(Resultados abertos no navegador: ${RELATORIO_ARQUIVO})${COLOR_RESET}"
        fi
        abrir_relatorio
    fi
    return 0
}

finish_relatorio() {
    local RC=$?
    trap - EXIT
    # Devolve o terminal e espera o tee gravar o restante do log
    exec 1>&3 2>&4 3>&- 4>&-
    wait "${RELATORIO_TEE_PID}" 2> /dev/null || true
    if gerar_relatorio final "${RC}"; then
        echo -e "${COLOR_BLUE}Relatório HTML: ${RELATORIO_ARQUIVO}${COLOR_RESET}"
        if [[ "${RELATORIO_ABERTO}" == "1" ]]; then
            echo "  (A aba já aberta no navegador foi atualizada com o resultado final.)"
        fi
        abrir_relatorio
    else
        echo -e "${COLOR_YELLOW}Não foi possível gerar o relatório HTML.${COLOR_RESET}"
    fi
    rm -rf "${RELATORIO_TMP}"
    exit "${RC}"
}

check_latest_nfe_version() {
    echo -e "${COLOR_BLUE}Verificando a última versão da biblioteca NF-e (fincatto/nfe)...${COLOR_RESET}"

    # Versão local declarada no pom.xml (primeira ocorrência de <version> = versão do projeto)
    LOCAL_VERSION=$(grep -m1 '<version>' pom.xml | sed -E 's/.*<version>(.*)<\/version>.*/\1/')

    # Última tag publicada no repositório original (ex: v5.0.63)
    LATEST_TAG=$(git ls-remote --tags --sort=-v:refname ${UPSTREAM_REPO_URL} 'v*' 2>/dev/null \
        | grep -v '\^{}' | head -n1 | sed -E 's/.*refs\/tags\/v?//')

    if [[ -z "$LATEST_TAG" ]]; then
        echo -e "  - ${COLOR_RED}Não foi possível consultar as tags do repositório original (sem conexão?).${COLOR_RESET}"
        echo ""
        return
    fi

    # Remove sufixo -SNAPSHOT para comparação
    LOCAL_VERSION_CLEAN="${LOCAL_VERSION%-SNAPSHOT}"

    echo -e "  - Versão local (pom.xml): ${LOCAL_VERSION}"
    echo -e "  - Última versão publicada (fincatto/nfe): ${LATEST_TAG}"

    if [[ "$LOCAL_VERSION_CLEAN" == "$LATEST_TAG" ]]; then
        echo -e "  - ${COLOR_GREEN}🎉 Você está na última versão da NF-e.${COLOR_RESET}"
        show_unreleased_changes
        show_open_pull_requests
        show_projetos_biblioteca
        oferecer_projetos_consumidores
    else
        NEWEST=$(printf '%s\n%s\n' "$LOCAL_VERSION_CLEAN" "$LATEST_TAG" | sort -V | tail -n1)
        if [[ "$NEWEST" == "$LATEST_TAG" ]]; then
            echo -e "  - ${COLOR_YELLOW}⚠️ Existe uma versão mais recente disponível: ${LATEST_TAG} (local: ${LOCAL_VERSION}).${COLOR_RESET}"
            ask_to_update
        else
            echo -e "  - ${COLOR_GREEN}Sua versão local (${LOCAL_VERSION}) é mais recente que a última tag publicada (${LATEST_TAG}).${COLOR_RESET}"
        fi
    fi
    echo ""
}

resolve_merge_conflicts() {
    echo -e "  - ${COLOR_YELLOW}O merge encontrou conflitos. Tentando resolver automaticamente os conflitos conhecidos...${COLOR_RESET}"

    # 1. Arquivos removidos no fork mas modificados no upstream: mantém removidos
    git status --porcelain | awk '$1 == "DU"' | cut -c4- | while IFS= read -r FILE; do
        echo "    - Mantendo removido: ${FILE}"
        git rm --quiet -- "$FILE"
    done

    # 2. pom.xml: usa a versão do upstream e reaplica os patches locais
    if git status --porcelain | grep -q '^UU pom.xml'; then
        echo "    - pom.xml: usando a versão nova do upstream e reaplicando patches locais (java ${LOCAL_JAVA_VERSION}, xmlsec ${LOCAL_XMLSEC_VERSION})..."
        git checkout --theirs -- pom.xml
        sed_arquivo pom.xml "s|<java.version>[^<]*</java.version>|<java.version>${LOCAL_JAVA_VERSION}</java.version>|"
        sed_arquivo pom.xml "/<artifactId>xmlsec<\/artifactId>/{n;s|<version>[^<]*</version>|<version>${LOCAL_XMLSEC_VERSION}</version>|;}"
        git add pom.xml
    fi

    # Se ainda restar algum conflito desconhecido, não arrisca: deixa para resolução manual
    if [[ -n "$(git diff --name-only --diff-filter=U)" ]]; then
        return 1
    fi
    return 0   # o commit do merge é feito depois de aplicar_padroes_fork
}

# Padrões do fork aplicados em todo merge de versão nova, antes do commit do merge
# (também quando não houve conflito, caso em que resolve_merge_conflicts não roda).
aplicar_padroes_fork() {
    local QTD
    # 1. O fork não mantém testes: remove também os testes novos trazidos pelo upstream
    QTD=$(git ls-files -- src/test | wc -l | tr -d ' ')
    if [[ "${QTD}" -gt 0 ]]; then
        echo "    - Removendo ${QTD} arquivo(s) de teste trazidos pelo upstream (o fork não mantém testes)..."
        git rm -r -q -f -- src/test   # -f: os testes novos ainda estão só no índice do merge
    fi

    # 2. pom.xml: java.version e xmlsec do fork, mesmo se o pom.xml mesclou sem conflito
    sed_arquivo pom.xml "s|<java.version>[^<]*</java.version>|<java.version>${LOCAL_JAVA_VERSION}</java.version>|"
    sed_arquivo pom.xml "/<artifactId>xmlsec<\/artifactId>/{n;s|<version>[^<]*</version>|<version>${LOCAL_XMLSEC_VERSION}</version>|;}"
    if ! git diff --quiet -- pom.xml; then
        echo "    - pom.xml: reaplicando patches locais (java ${LOCAL_JAVA_VERSION}, xmlsec ${LOCAL_XMLSEC_VERSION})..."
        git add pom.xml
    fi
}

# --- Projetos consumidores da biblioteca ---

# Lê no pom.xml a dependência da biblioteca (groupId em NFE_GROUP_IDS, artifactId nfe).
# Escreve "<propriedade><TAB><versão>": a propriedade fica vazia quando a versão está
# fixa no <version> da dependência. Não escreve nada se o projeto não usa a biblioteca.
# Ignora comentários XML (ex.: <!--<version>3.0.7</version>-->).
ler_dependencia_nfe() {
    LC_ALL=C awk -v grupos="${NFE_GROUP_IDS}" '
        BEGIN { n = split(grupos, g, " "); for (i = 1; i <= n; i++) ok[g[i]] = 1 }
        {
            sub(/\r$/, "")
            # Remove os comentários, inclusive os de várias linhas
            linha = ""
            while (length($0) > 0) {
                if (comentario) {
                    f = index($0, "-->")
                    if (!f) { $0 = ""; break }
                    $0 = substr($0, f + 3); comentario = 0
                } else {
                    i = index($0, "<!--")
                    if (!i) { linha = linha $0; break }
                    linha = linha substr($0, 1, i - 1); $0 = substr($0, i + 4); comentario = 1
                }
            }
            $0 = linha
        }
        /<properties>/ { em_props = 1 }
        /<\/properties>/ { em_props = 0 }
        em_props && match($0, /<[A-Za-z0-9_.-]+>[^<]*<\//) {
            t = substr($0, RSTART + 1, RLENGTH - 3); p = index(t, ">")
            nome = substr(t, 1, p - 1); if (!(nome in props)) props[nome] = substr(t, p + 1)
        }
        # Dentro de <exclusions> há outros groupId/artifactId: não são os da dependência
        /<exclusions>/ { excl = 1 }
        /<dependency>/ { dep = 1; excl = 0; grp = art = ver = "" }
        dep && !excl && match($0, /<groupId>[^<]*<\/groupId>/) { grp = substr($0, RSTART + 9, RLENGTH - 19) }
        dep && !excl && match($0, /<artifactId>[^<]*<\/artifactId>/) { art = substr($0, RSTART + 12, RLENGTH - 25) }
        dep && !excl && match($0, /<version>[^<]*<\/version>/) { ver = substr($0, RSTART + 9, RLENGTH - 19) }
        /<\/exclusions>/ { excl = 0 }
        /<\/dependency>/ {
            if (dep && (grp in ok) && art == "nfe" && ver != "" && achou == "") achou = ver
            dep = 0
        }
        END {
            if (achou == "") exit
            if (achou ~ /^\$\{.*\}$/) {
                nome = substr(achou, 3, length(achou) - 3)
                printf "%s\t%s\n", nome, props[nome]
            } else printf "\t%s\n", achou
        }' "$1" 2> /dev/null
}

# Troca a versão da biblioteca no pom.xml. $1 = pom.xml, $2 = propriedade (vazia = versão
# fixa na dependência), $3 = versão nova. Só mexe na propriedade (dentro de <properties>) ou
# no <version> da própria dependência da biblioteca; linhas comentadas ficam como estão. Preserva fim de linha CRLF.
atualizar_dependencia_nfe() {
    local POM="$1" PROP="$2" VERSAO="$3" TMP_POM="${1}.tmp.$$" RC=0 SEM_NL=0
    # Sem quebra de linha no fim do arquivo: mantém assim (evita diff à toa)
    [[ -n "$(tail -c 1 "${POM}")" ]] && SEM_NL=1
    LC_ALL=C awk -v grupos="${NFE_GROUP_IDS}" -v prop="${PROP}" -v versao="${VERSAO}" -v sem_nl="${SEM_NL}" '
        BEGIN { n = split(grupos, g, " "); for (i = 1; i <= n; i++) ok[g[i]] = 1 }
        function out(x) { if (tem) printf "%s\n", pend; pend = x; tem = 1 }
        function troca_tag(linha, tag,    ini, fim, a, b) {
            ini = "<" tag ">"; fim = "</" tag ">"
            if (index(linha, "<!--")) return linha
            a = index(linha, ini); if (!a) return linha
            b = index(substr(linha, a + length(ini)), fim); if (!b) return linha
            return substr(linha, 1, a + length(ini) - 1) versao substr(linha, a + length(ini) + b - 1)
        }
        # Propriedade: só dentro de <properties> (o mesmo nome pode aparecer em plugins, ex.: <nfe.version>${nfe.version}</nfe.version>)
        prop != "" && /<properties>/ { em_props = 1 }
        prop != "" { out(em_props ? troca_tag($0, prop) : $0); if ($0 ~ /<\/properties>/) em_props = 0; next }
        /<dependency>/ { dep = 1; nl = 0; excl = 0; grp = art = "" }
        dep {
            buf[++nl] = $0; ex[nl] = excl
            if ($0 ~ /<exclusions>/) ex[nl] = excl = 1
            if (!excl && !index($0, "<!--") && match($0, /<groupId>[^<]*<\/groupId>/)) grp = substr($0, RSTART + 9, RLENGTH - 19)
            if (!excl && !index($0, "<!--") && match($0, /<artifactId>[^<]*<\/artifactId>/)) art = substr($0, RSTART + 12, RLENGTH - 25)
            if ($0 ~ /<\/exclusions>/) excl = 0
            if ($0 ~ /<\/dependency>/) {
                alvo = (grp in ok) && art == "nfe"
                for (i = 1; i <= nl; i++) out((alvo && !ex[i]) ? troca_tag(buf[i], "version") : buf[i])
                dep = 0
            }
            next
        }
        { out($0) }
        END {
            for (i = 1; dep && i <= nl; i++) out(buf[i])
            if (tem) printf (sem_nl == 1 ? "%s" : "%s\n"), pend
        }' "${POM}" > "${TMP_POM}" \
        && cat "${TMP_POM}" > "${POM}" || RC=1
    rm -f "${TMP_POM}"
    return ${RC}
}

# Monta a lista de projetos consumidores: PROJETOS_DIRS, se preenchida; senão, os
# repositórios git diretamente dentro de PROJETOS_BASE_DIR (exceto o próprio fork).
# Preenche PROJ_DIR, PROJ_PROP, PROJ_VER e PROJ_ANTIGO (1 = versão principal mais antiga).
descobrir_projetos() {
    local CANDIDATOS=() DIR INFO PROP VER MAIOR_NOVA
    PROJ_DIR=(); PROJ_PROP=(); PROJ_VER=(); PROJ_ANTIGO=()
    if [[ ${#PROJETOS_DIRS[@]} -gt 0 ]]; then
        CANDIDATOS=("${PROJETOS_DIRS[@]}")
    else
        for DIR in "${PROJETOS_BASE_DIR}"/*/; do
            [[ -d "${DIR}" ]] && CANDIDATOS+=("${DIR%/}")
        done
    fi
    MAIOR_NOVA="${LATEST_TAG%%.*}"
    for DIR in ${CANDIDATOS[@]+"${CANDIDATOS[@]}"}; do
        [[ -e "${DIR}/.git" && -f "${DIR}/pom.xml" ]] || continue
        [[ "$(cd "${DIR}" && pwd)" == "${FORK_DIR}" ]] && continue
        INFO=$(ler_dependencia_nfe "${DIR}/pom.xml")
        [[ -n "${INFO}" ]] || continue
        PROP="${INFO%%"${TAB}"*}"
        VER="${INFO#*"${TAB}"}"
        PROJ_DIR+=("${DIR}")
        PROJ_PROP+=("${PROP}")
        PROJ_VER+=("${VER}")
        if [[ "${VER%%.*}" =~ ^[0-9]+$ && "${VER%%.*}" -lt "${MAIOR_NOVA}" ]]; then
            PROJ_ANTIGO+=(1)
        else
            PROJ_ANTIGO+=(0)
        fi
    done
}

# Menu logo depois do "Deseja criar a branch...?": escolhe os projetos que irão para a
# versão nova. Preenche PROJETOS_SELECIONADOS com os índices escolhidos (pode ficar vazia).
# $1 = apos_merge (padrão: chamado antes do merge do fork) | agora (fork já atualizado).
selecionar_projetos() {
    local MOMENTO="${1:-apos_merge}"
    local TOTAL I NOME LARG=0 LARG_BR=0 BRANCH ESCOLHA TOKEN SEL INVALIDO TEM_ANTIGO=0 TEM_ATUAL=0
    local BRANCHES=()
    PROJETOS_SELECIONADOS=()
    descobrir_projetos
    TOTAL=${#PROJ_DIR[@]}

    echo ""
    if [[ "${TOTAL}" -eq 0 ]]; then
        echo -e "  - ${COLOR_YELLOW}Nenhum projeto que use a biblioteca foi encontrado em '${PROJETOS_BASE_DIR}'.${COLOR_RESET}"
        echo "    Só o fork será atualizado. (Para procurar em outra pasta: PROJETOS_BASE_DIR=/outra/pasta $0)"
        return
    fi

    for ((I = 0; I < TOTAL; I++)); do
        NOME=$(basename "${PROJ_DIR[$I]}")
        BRANCH=$(git -C "${PROJ_DIR[$I]}" rev-parse --abbrev-ref HEAD 2> /dev/null || echo "?")
        BRANCHES+=("${BRANCH}")
        (( ${#NOME} > LARG )) && LARG=${#NOME}
        (( ${#BRANCH} > LARG_BR )) && LARG_BR=${#BRANCH}
    done

    while true; do
        echo -e "${COLOR_BLUE}  Selecione o projeto para atualizar a versão para ${LATEST_TAG}:${COLOR_RESET}"
        echo "    (projetos que usam a biblioteca em ${PROJETOS_BASE_DIR})"
        for ((I = 0; I < TOTAL; I++)); do
            printf "    %2d) %-*s  branch atual: %-*s  versão: %s" "$((I + 1))" "${LARG}" \
                "$(basename "${PROJ_DIR[$I]}")" "${LARG_BR}" "${BRANCHES[$I]}" "${PROJ_VER[$I]}"
            if [[ "${PROJ_ANTIGO[$I]}" == "1" ]]; then
                TEM_ANTIGO=1
                echo -e "  ${COLOR_YELLOW}⚠ versão antiga (fora do T)${COLOR_RESET}"
            elif [[ "${PROJ_VER[$I]}" == "${LATEST_TAG}" ]]; then
                TEM_ATUAL=1
                echo -e "  ${COLOR_GREEN}✔ já está na ${LATEST_TAG} (fora do T)${COLOR_RESET}"
            else
                echo ""
            fi
        done
        if [[ "${TEM_ANTIGO}${TEM_ATUAL}" == "11" ]]; then
            echo "     T) Todos (exceto as versões antigas e os já atualizados)"
        elif [[ "${TEM_ANTIGO}" == "1" ]]; then
            echo "     T) Todos (exceto as versões antigas)"
        elif [[ "${TEM_ATUAL}" == "1" ]]; then
            echo "     T) Todos (exceto os já atualizados)"
        else
            echo "     T) Todos"
        fi
        if [[ "${MOMENTO}" == "agora" ]]; then
            echo "     0) Nenhum"
        else
            echo "     0) Nenhum (atualiza só o fork)"
        fi
        mostrar_relatorio_parcial
        read -r -p "  Projeto(s) (ex.: 1 ou 1,4): " ESCOLHA

        PROJETOS_SELECIONADOS=()
        SEL=" "
        INVALIDO=""
        for TOKEN in ${ESCOLHA//,/ }; do
            if [[ "${TOKEN}" == [Tt] ]]; then
                for ((I = 0; I < TOTAL; I++)); do
                    [[ "${PROJ_ANTIGO[$I]}" == "1" || "${PROJ_VER[$I]}" == "${LATEST_TAG}" ]] || SEL="${SEL}${I} "
                done
            elif [[ "${TOKEN}" == "0" ]]; then
                :
            elif [[ "${TOKEN}" =~ ^[0-9]+$ ]] && (( TOKEN >= 1 && TOKEN <= TOTAL )); then
                SEL="${SEL}$((TOKEN - 1)) "
            else
                INVALIDO="${TOKEN}"
                break
            fi
        done
        if [[ -n "${INVALIDO}" ]]; then
            echo -e "  - ${COLOR_RED}Opção inválida: '${INVALIDO}'. Digite números de 1 a ${TOTAL}, T ou 0.${COLOR_RESET}"
            echo ""
            continue
        fi
        # Mantém a ordem do menu e sem repetições
        for ((I = 0; I < TOTAL; I++)); do
            [[ "${SEL}" == *" ${I} "* ]] && PROJETOS_SELECIONADOS+=("${I}")
        done
        break
    done

    if [[ ${#PROJETOS_SELECIONADOS[@]} -eq 0 ]]; then
        if [[ "${MOMENTO}" == "agora" ]]; then
            echo -e "  - ${COLOR_YELLOW}Nenhum projeto selecionado: projetos consumidores não alterados.${COLOR_RESET}"
        else
            echo -e "  - ${COLOR_YELLOW}Nenhum projeto selecionado: só o fork será atualizado.${COLOR_RESET}"
        fi
    else
        echo -n "  - Selecionado(s): "
        for I in "${PROJETOS_SELECIONADOS[@]}"; do echo -n "$(basename "${PROJ_DIR[$I]}") "; done
        if [[ "${MOMENTO}" == "agora" ]]; then
            echo ""
        else
            echo "(serão preparados depois do merge do fork)."
        fi
        for I in "${PROJETOS_SELECIONADOS[@]}"; do
            if [[ "${PROJ_ANTIGO[$I]}" == "1" ]]; then
                echo -e "    ${COLOR_YELLOW}⚠ $(basename "${PROJ_DIR[$I]}") sai da ${PROJ_VER[$I]} direto para a ${LATEST_TAG}: revise a compilação com atenção.${COLOR_RESET}"
            fi
        done
    fi
}

# Layouts do DANFE do projeto ($1 = pasta), já na branch nova: troca pelo modelo que atende às Notas
# Técnicas. Só roda com ATUALIZAR_DANFE=1, ligado pela resposta "S" do usuário.
atualizar_danfe_projeto() {
    [[ "${ATUALIZAR_DANFE:-0}" == "1" ]] || return 0
    tem_python && [[ -f "${DANFE_GERADOR}" ]] || return 0
    rodar_python "${DANFE_GERADOR}" --aplicar "$1" || true
    DANFE_ALTERADO=1
}

# Prepara UM projeto consumidor ($1 = índice em PROJ_DIR): cria/muda para a branch
# nfe_XXXX e atualiza a versão da biblioteca no pom.xml. Retorna 1 (sem abortar o script)
# se algo impedir a preparação.
prepare_consumer_project() {
    local IDX="$1" DIR NOME INFO
    DIR="${PROJ_DIR[$IDX]}"
    NOME=$(basename "${DIR}")

    echo ""
    echo -e "${COLOR_BLUE}  Preparando '${NOME}'...${COLOR_RESET}"
    if git -C "${DIR}" show-ref --verify --quiet "refs/heads/${NEW_BRANCH}"; then
        echo -e "  - ${COLOR_YELLOW}A branch '${NEW_BRANCH}' já existe em '${NOME}'. Mudando para ela...${COLOR_RESET}"
        if ! git -C "${DIR}" checkout --quiet "${NEW_BRANCH}"; then
            echo -e "  - ${COLOR_RED}Não foi possível mudar para a branch '${NEW_BRANCH}' em '${NOME}' (alterações pendentes?).${COLOR_RESET}"
            return 1
        fi
    else
        echo "  - Criando a branch '${NEW_BRANCH}' em '${NOME}' (a partir de $(git -C "${DIR}" rev-parse --abbrev-ref HEAD))..."
        if ! git -C "${DIR}" checkout --quiet -b "${NEW_BRANCH}"; then
            echo -e "  - ${COLOR_RED}Não foi possível criar a branch '${NEW_BRANCH}' em '${NOME}'.${COLOR_RESET}"
            return 1
        fi
    fi

    # Relê o pom.xml da branch agora em uso (pode ser diferente se a branch já existia)
    INFO=$(ler_dependencia_nfe "${DIR}/pom.xml")
    if [[ -z "${INFO}" ]]; then
        echo -e "  - ${COLOR_RED}O pom.xml de '${NOME}' nesta branch não depende da biblioteca. Versão não alterada.${COLOR_RESET}"
        return 1
    fi
    if ! atualizar_dependencia_nfe "${DIR}/pom.xml" "${INFO%%"${TAB}"*}" "${LATEST_TAG}"; then
        echo -e "  - ${COLOR_RED}Não foi possível atualizar o pom.xml de '${NOME}'.${COLOR_RESET}"
        return 1
    fi
    INFO=$(ler_dependencia_nfe "${DIR}/pom.xml")
    if [[ -n "${INFO%%"${TAB}"*}" ]]; then
        echo -e "  - ${COLOR_GREEN}pom.xml de '${NOME}' atualizado: <${INFO%%"${TAB}"*}>${INFO#*"${TAB}"}</${INFO%%"${TAB}"*}>${COLOR_RESET}"
    else
        echo -e "  - ${COLOR_GREEN}pom.xml de '${NOME}' atualizado: dependência nfe na versão ${INFO#*"${TAB}"}${COLOR_RESET}"
    fi
    echo "    (Alteração NÃO commitada — revise na IDE antes de commitar.)"
    atualizar_danfe_projeto "${DIR}"
    PROJETOS_PREPARADOS+=("${NOME}")
    return 0
}

# Prepara os projetos escolhidos em selecionar_projetos (chamada só depois do merge do fork)
update_consumer_projects() {
    local I FEITOS=" "
    for I in ${PROJETOS_SELECIONADOS[@]+"${PROJETOS_SELECIONADOS[@]}"}; do
        if prepare_consumer_project "${I}"; then
            FEITOS="${FEITOS}${I} "
        fi
    done

    # Refaz a seção de layouts do relatório HTML com a situação depois da alteração
    if [[ "${DANFE_ALTERADO:-0}" == "1" && -n "${RELATORIO_DANFE:-}" ]]; then
        rodar_python "${DANFE_GERADOR}" --base "${PROJETOS_BASE_DIR}" --nt-url "${NT_PORTAL_URL}" \
            --meses "${NT_MESES}" --json "${RELATORIO_DANFE}" > /dev/null || true
    fi

    # Lembra dos projetos que ficaram sem preparar
    [[ ${#PROJ_DIR[@]} -gt 0 ]] && echo ""
    for ((I = 0; I < ${#PROJ_DIR[@]}; I++)); do
        if [[ "${FEITOS}" != *" ${I} "* && "${PROJ_VER[$I]}" != "${LATEST_TAG}" ]]; then
            echo -e "  - ${COLOR_YELLOW}Projeto '$(basename "${PROJ_DIR[$I]}")' não alterado (versão ${PROJ_VER[$I]}). Se precisar, crie a branch '${NEW_BRANCH}' e atualize o pom.xml manualmente.${COLOR_RESET}"
        fi
    done
}

# Fork já na última versão (ex.: merge com conflito concluído à mão): se algum projeto
# consumidor ainda usa uma versão anterior, oferece prepará-los agora.
oferecer_projetos_consumidores() {
    local I PENDENTES=()
    [[ -t 0 ]] || return 0
    if git rev-parse -q --verify MERGE_HEAD > /dev/null 2>&1; then
        echo -e "  - ${COLOR_YELLOW}Há um merge em andamento no fork. Termine-o (git commit) e rode o script de novo para preparar os projetos consumidores.${COLOR_RESET}"
        return 0
    fi

    descobrir_projetos
    for ((I = 0; I < ${#PROJ_DIR[@]}; I++)); do
        # Versão anterior à do fork (ou não identificada)
        if [[ "${PROJ_VER[$I]}" != "${LATEST_TAG}" && \
              "$(printf '%s\n%s\n' "${PROJ_VER[$I]%-SNAPSHOT}" "${LATEST_TAG}" | sort -V | tail -n1)" == "${LATEST_TAG}" ]]; then
            PENDENTES+=("$(basename "${PROJ_DIR[$I]}") (${PROJ_VER[$I]:-?})")
        fi
    done
    [[ ${#PENDENTES[@]} -gt 0 ]] || return 0

    NEW_BRANCH="nfe_$(echo "$LATEST_TAG" | tr -d '.')"
    echo ""
    echo -e "  - ${COLOR_YELLOW}${#PENDENTES[@]} projeto(s) consumidor(es) ainda usam uma versão anterior à ${LATEST_TAG}:${COLOR_RESET}"
    for I in "${PENDENTES[@]}"; do echo "      ${I}"; done

    # Mostra direto o menu numerado (0 ou Enter = nenhum)
    selecionar_projetos agora
    [[ ${#PROJETOS_SELECIONADOS[@]} -gt 0 ]] || return 0
    # Aqui não houve a pergunta "Deseja criar a branch...?": confirma os layouts à parte
    mostrar_relatorio_parcial
    read -r -p "  Deseja também atualizar os layouts do DANFE (jrxml/jasper) desses projetos? (s/N) " RESPOSTA
    if [[ "${RESPOSTA}" =~ ^[SsYy]$ ]]; then ATUALIZAR_DANFE=1; fi
    update_consumer_projects
    show_final_reminder
}

show_final_reminder() {
    local LISTA
    if [[ ${#PROJETOS_PREPARADOS[@]} -gt 0 ]]; then
        LISTA=$(printf '%s, ' "${PROJETOS_PREPARADOS[@]}")
        LISTA="${LISTA%, }"
    else
        LISTA="nenhum projeto consumidor foi preparado"
    fi
    echo ""
    echo -e "${COLOR_BLUE}--- Próximos passos (manuais) ---${COLOR_RESET}"
    echo "  1. Compile o projeto NF-e (fork) na IDE."
    echo "  2. Compile o(s) projeto(s) consumidor(es): ${LISTA}."
    [[ "${DANFE_ALTERADO:-0}" == "1" ]] && echo "     Nos que tiveram os layouts do DANFE atualizados, gere um DANFE de teste."
    echo "  3. Teste a emissão das NF-es antes de fazer commit/push definitivo."
}

show_available_changes() {
    # Lista os commits do upstream entre a versão local e a nova (requer as tags,
    # baixadas no fetch inicial). Oculta os commits automáticos do maven-release-plugin.
    if ! git rev-parse -q --verify "v${LOCAL_VERSION_CLEAN}" > /dev/null 2>&1 || \
       ! git rev-parse -q --verify "v${LATEST_TAG}" > /dev/null 2>&1; then
        return
    fi
    echo ""
    echo -e "${COLOR_BLUE}  --- Alterações disponíveis (v${LOCAL_VERSION_CLEAN} -> v${LATEST_TAG}) ---${COLOR_RESET}"
    # Ordena pelo número do PR (#1231) em ordem crescente: mais antigo em cima, mais
    # recente embaixo. Commits sem número de PR ficam no final, em ordem cronológica.
    # Colunas: hash, "(#1231)" (retirado do final da mensagem), "(autor)", "(dd/mm/aaaa)"
    # (data em que o commit entrou no upstream) e a mensagem, alinhadas pela maior largura.
    git log --date=format:'%d/%m/%Y' --format='%h%x09%s%x09%an%x09%cd' --no-merges --reverse "v${LOCAL_VERSION_CLEAN}..v${LATEST_TAG}" \
        | grep -vE '\[maven-release-plugin\]' \
        | awk -F '\t' '{
            k = 999999999; msg = $2; pr = ""
            if (match(msg, /\(#[0-9]+\)[^#]*$/)) {
                pr = substr(msg, RSTART, RLENGTH); sub(/\).*/, ")", pr)
                k = substr(pr, 3) + 0
                msg = substr(msg, 1, RSTART - 1) substr(msg, RSTART + length(pr))
                sub(/ +$/, "", msg)
            }
            print k "\t" $1 "\t" pr "\t(" $3 ")\t(" $4 ")\t" msg
        }' \
        | sort -s -n -t $'\t' -k1,1 \
        | cut -f2- \
        | awk -F '\t' '{
            hash[NR] = $1; pr[NR] = $2; aut[NR] = $3; dt[NR] = $4; msg[NR] = $5
            if (length($2) > wp) wp = length($2)
            if (length($3) > wa) wa = length($3)
        }
        END {
            for (i = 1; i <= NR; i++)
                printf "    %s %-*s %-*s %s %s\n", hash[i], wp, pr[i], wa, aut[i], dt[i], msg[i]
        }'
    TOTAL_COMMITS=$(git rev-list --count "v${LOCAL_VERSION_CLEAN}..v${LATEST_TAG}")
    echo -e "    ${COLOR_YELLOW}(${TOTAL_COMMITS} commits no total; commits automáticos de release ocultados)${COLOR_RESET}"
    show_unreleased_changes
    show_open_pull_requests
}

show_unreleased_changes() {
    # Lista (apenas para informação) os commits que já estão no master do upstream
    # mas ainda não saíram em nenhuma release (posteriores à última tag).
    # Eles NÃO entram no merge — só virão quando a Fincatto publicar a próxima versão.
    local REF="${UPSTREAM_REMOTE}/${UPSTREAM_BRANCH}"
    if ! git rev-parse -q --verify "v${LATEST_TAG}" > /dev/null 2>&1 || \
       ! git rev-parse -q --verify "${REF}" > /dev/null 2>&1; then
        return
    fi
    local PENDENTES
    PENDENTES=$(git log --oneline --no-decorate --no-merges "v${LATEST_TAG}..${REF}" | grep -vE '\[maven-release-plugin\]' || true)
    if [[ -z "$PENDENTES" ]]; then
        return
    fi
    echo ""
    echo -e "${COLOR_BLUE}  --- Já no ${REF}, ainda sem release (posteriores à v${LATEST_TAG}) ---${COLOR_RESET}"
    echo "$PENDENTES" | sed 's/^/    /'
    echo -e "    ${COLOR_YELLOW}(Não entram no merge; virão na próxima versão publicada pela Fincatto.)${COLOR_RESET}"

    # Orientação sobre antecipar esses commits via cherry-pick
    local EXEMPLO_HASH
    EXEMPLO_HASH=$(echo "$PENDENTES" | head -n1 | awk '{print $1}')
    echo ""
    echo -e "    ${COLOR_YELLOW}Recomendação: aguarde a próxima versão publicada antes de trazer esses commits.${COLOR_RESET}"
    echo "    Se precisar de algum deles antes (ex.: prazo legal de uma Nota Técnica), é possível"
    echo "    aplicá-lo na branch nova com cherry-pick:"
    echo "        git cherry-pick ${EXEMPLO_HASH}"
    echo "    Por que não é o ideal:"
    echo "      - O commit fica duplicado (hash diferente do upstream); quando a próxima versão"
    echo "        sair, o merge da tag pode gerar conflitos nesses mesmos arquivos."
    echo "      - O código ainda não passou pelo processo de release da Fincatto e pode ser"
    echo "        ajustado/corrigido antes da publicação."
    echo "      - A versão no pom.xml continuaria ${LATEST_TAG}, mas com código diferente da"
    echo "        ${LATEST_TAG} oficial, dificultando saber o que está realmente em produção."
}

show_open_pull_requests() {
    # Lista os Pull Requests abertos no repositório original (API pública do GitHub,
    # sem autenticação). São propostas ainda em análise: não estão nem no master.
    if ! command -v curl > /dev/null 2>&1 || ! command -v jq > /dev/null 2>&1; then
        echo -e "    ${COLOR_YELLOW}(curl/jq não encontrados — não foi possível listar os Pull Requests abertos.)${COLOR_RESET}"
        return
    fi
    local REPO_PATH API_JSON TOTAL_PRS
    REPO_PATH=$(echo "${UPSTREAM_REPO_URL}" | sed -E 's|^https://github.com/||; s|\.git$||')

    # -L: o repositório pode ter sido transferido (ex.: fincatto/nfe -> wmixvideo/nfe)
    API_JSON=$(curl -sfL --max-time 15 -H "Accept: application/vnd.github+json" \
        "https://api.github.com/repos/${REPO_PATH}/pulls?state=open&per_page=100") || API_JSON=""
    if [[ -z "$API_JSON" ]] || ! TOTAL_PRS=$(echo "$API_JSON" | jq 'if type == "array" then length else error end' 2>/dev/null); then
        echo ""
        echo -e "    ${COLOR_YELLOW}(Não foi possível consultar os Pull Requests abertos no GitHub — sem conexão ou limite da API atingido.)${COLOR_RESET}"
        return
    fi

    echo ""
    if [[ "$TOTAL_PRS" -eq 0 ]]; then
        echo -e "${COLOR_BLUE}  --- Pull Requests abertos em ${REPO_PATH}: nenhum ---${COLOR_RESET}"
        return
    fi
    # Nome atual do repositório (após eventual transferência), ex.: wmixvideo/nfe
    REPO_PATH=$(echo "$API_JSON" | jq -r '.[0].base.repo.full_name // empty')
    [[ -z "$REPO_PATH" ]] && REPO_PATH=$(echo "${UPSTREAM_REPO_URL}" | sed -E 's|^https://github.com/||; s|\.git$||')
    [[ "$TOTAL_PRS" -ge 100 ]] && TOTAL_PRS="100+"
    echo -e "${COLOR_BLUE}  --- Pull Requests abertos em ${REPO_PATH}: ${TOTAL_PRS} ---${COLOR_RESET}"
    # Ordena pelo número do PR em ordem crescente: mais antigo em cima, mais recente embaixo.
    # Colunas: "(#número)", "(autor)", "(dd/mm/aaaa)" (data de abertura) e o título,
    # alinhadas pela maior largura.
    echo "$API_JSON" | jq -r '
        sort_by(.number)
        | map({pr: "(#\(.number))", aut: "(\(.user.login))",
                dt: "(\(.created_at[:10] | split("-") | reverse | join("/")))", titulo: .title})
        | (map(.pr | length) | max) as $wp
        | (map(.aut | length) | max) as $wa
        | .[]
        | "    \(.pr)\(" " * ($wp - (.pr | length) + 1))\(.aut)\(" " * ($wa - (.aut | length) + 1))\(.dt) \(.titulo)"'
    echo -e "    ${COLOR_YELLOW}(Ainda em análise pela Fincatto: não estão no master e podem ser alterados ou recusados.)${COLOR_RESET}"
}

# Lista, só para consulta, os projetos em PROJETOS_BASE_DIR que usam a biblioteca: branch, versão
# e se já estão na última versão publicada (LATEST_TAG). Não altera nada.
listar_projetos_biblioteca() {
    local TOTAL I NOME BRANCH LARG=0 LARG_BR=0 BRANCHES=()
    descobrir_projetos
    TOTAL=${#PROJ_DIR[@]}
    if [[ "${TOTAL}" -eq 0 ]]; then
        echo -e "  - ${COLOR_YELLOW}Nenhum projeto que use a biblioteca foi encontrado em '${PROJETOS_BASE_DIR}'.${COLOR_RESET}"
        return
    fi
    for ((I = 0; I < TOTAL; I++)); do
        NOME=$(basename "${PROJ_DIR[$I]}")
        BRANCH=$(git -C "${PROJ_DIR[$I]}" rev-parse --abbrev-ref HEAD 2> /dev/null || echo "?")
        BRANCHES+=("${BRANCH}")
        (( ${#NOME} > LARG )) && LARG=${#NOME}
        (( ${#BRANCH} > LARG_BR )) && LARG_BR=${#BRANCH}
    done
    echo "    (em ${PROJETOS_BASE_DIR}; última versão publicada: ${LATEST_TAG})"
    for ((I = 0; I < TOTAL; I++)); do
        printf "    %2d) %-*s  branch atual: %-*s  versão: %-14s" "$((I + 1))" "${LARG}" \
            "$(basename "${PROJ_DIR[$I]}")" "${LARG_BR}" "${BRANCHES[$I]}" "${PROJ_VER[$I]}"
        if [[ "${PROJ_VER[$I]}" == "${LATEST_TAG}" ]]; then
            echo -e "  ${COLOR_GREEN}✔ atualizado${COLOR_RESET}"
        elif [[ "$(maior_versao "${PROJ_VER[$I]}" "${LATEST_TAG}")" == "${PROJ_VER[$I]}" ]]; then
            echo -e "  ${COLOR_GREEN}✔ atualizado (versão mais nova que a ${LATEST_TAG})${COLOR_RESET}"
        elif [[ "${PROJ_ANTIGO[$I]}" == "1" ]]; then
            echo -e "  ${COLOR_RED}✖ desatualizado: versão principal antiga (a última é ${LATEST_TAG})${COLOR_RESET}"
        else
            echo -e "  ${COLOR_YELLOW}⚠ desatualizado (a última é ${LATEST_TAG})${COLOR_RESET}"
        fi
    done
}

# Seção "Projetos que possuem a lib ...", logo abaixo dos Pull Requests (com ou sem versão nova)
show_projetos_biblioteca() {
    echo ""
    echo -e "${COLOR_BLUE}  --- Projetos que possuem a lib ${BIBLIOTECA_NOME} ---${COLOR_RESET}"
    listar_projetos_biblioteca
}

ask_to_update() {
    show_available_changes

    # Logo abaixo dos Pull Requests: projetos que usam a biblioteca e se já estão na última versão
    show_projetos_biblioteca

    # Se não estiver rodando em um terminal interativo, apenas informa e não pergunta
    if [[ ! -t 0 ]]; then
        echo "    Recomendação: Execute o script em um terminal para poder atualizar interativamente."
        return
    fi

    # Nome da nova branch derivado da versão: 5.0.63 -> nfe_5063
    NEW_BRANCH="nfe_$(echo "$LATEST_TAG" | tr -d '.')"

    echo ""
    echo "    Respondendo S, você escolhe os projetos; neles, os layouts do DANFE (jrxml/jasper) que não atendem"
    echo "    às Notas Técnicas também serão atualizados (ver a seção de layouts, acima)."
    mostrar_relatorio_parcial
    read -r -p "  Deseja criar a branch '${NEW_BRANCH}' e atualizá-la para a versão ${LATEST_TAG} agora? (s/N) " RESPOSTA
    # Não: encerra o script (a lista de projetos já apareceu acima, antes da pergunta)
    if [[ ! "$RESPOSTA" =~ ^[SsYy]$ ]]; then
        echo -e "  - ${COLOR_YELLOW}Atualização adiada. Você pode atualizar depois criando a branch:${COLOR_RESET}"
        echo "    git checkout -b ${NEW_BRANCH} && git merge v${LATEST_TAG}"
        exit 0
    fi
    if [[ "$RESPOSTA" =~ ^[SsYy]$ ]]; then
        ATUALIZAR_DANFE=1   # o "S" também autoriza trocar os layouts do DANFE dos projetos selecionados
        # Escolhe já os projetos consumidores; eles só são alterados depois do merge do fork
        selecionar_projetos

        echo ""
        echo -e "${COLOR_BLUE}Atualizando para a versão ${LATEST_TAG}...${COLOR_RESET}"
        git fetch --quiet ${UPSTREAM_REMOTE} --tags

        if git show-ref --verify --quiet "refs/heads/${NEW_BRANCH}"; then
            echo -e "  - ${COLOR_YELLOW}A branch '${NEW_BRANCH}' já existe. Mudando para ela...${COLOR_RESET}"
            git checkout "${NEW_BRANCH}"
        else
            echo -e "  - Criando a branch '${NEW_BRANCH}' a partir da branch atual ($(git rev-parse --abbrev-ref HEAD))..."
            git checkout -b "${NEW_BRANCH}"
        fi

        # Merge sem commit: os padrões do fork entram no próprio commit do merge
        MERGE_OK=0
        if git merge --no-commit --no-ff --quiet "v${LATEST_TAG}" > /dev/null 2>&1; then
            MERGE_OK=1
        elif git rev-parse -q --verify MERGE_HEAD > /dev/null 2>&1 && resolve_merge_conflicts; then
            # (sem MERGE_HEAD o merge nem começou, ex.: alterações locais pendentes)
            MERGE_OK=1
        fi
        if [[ "$MERGE_OK" -eq 1 ]]; then
            aplicar_padroes_fork
            if git rev-parse -q --verify MERGE_HEAD > /dev/null 2>&1; then
                git commit --no-edit --quiet
            elif ! git diff --cached --quiet; then
                # Branch já estava com a versão nova: registra só os ajustes do fork
                git commit --quiet -m "Aplica os padrões do fork à versão ${LATEST_TAG} (Java ${LOCAL_JAVA_VERSION}, sem testes)"
            fi
        fi

        if [[ "$MERGE_OK" -eq 1 ]]; then
            echo -e "  - ${COLOR_GREEN}🎉 Branch '${NEW_BRANCH}' atualizada com sucesso para a versão ${LATEST_TAG}.${COLOR_RESET}"
            echo "    Compile com 'mvn clean install': com --release ${LOCAL_JAVA_VERSION}, o compilador aponta código do"
            echo "    upstream que use recursos do Java 9+ (ex.: List.of, readAllBytes), a adaptar à mão."

            # Push da nova branch (substitui o 'Sync Fork' da página do GitHub)
            echo ""
            mostrar_relatorio_parcial
            read -r -p "  Deseja enviar a branch '${NEW_BRANCH}' para o seu fork no GitHub agora (git push)? (s/N) " RESPOSTA_PUSH
            if [[ "$RESPOSTA_PUSH" =~ ^[SsYy]$ ]]; then
                git push -u origin "${NEW_BRANCH}"
                echo -e "  - ${COLOR_GREEN}Branch '${NEW_BRANCH}' enviada para o GitHub.${COLOR_RESET}"
            else
                echo -e "  - ${COLOR_YELLOW}Push adiado. Envie depois com: git push -u origin ${NEW_BRANCH}${COLOR_RESET}"
            fi

            # Prepara os projetos consumidores escolhidos (branch + versão no pom.xml)
            update_consumer_projects
            show_final_reminder
        else
            echo -e "  - ${COLOR_RED}⚠️ O merge encontrou conflitos que o script não sabe resolver sozinho.${COLOR_RESET}"
            echo "    Arquivos ainda em conflito:"
            git diff --name-only --diff-filter=U | sed 's/^/      - /'
            echo "    Resolva os conflitos manualmente e finalize com 'git commit',"
            echo "    ou desfaça a tentativa com 'git merge --abort'."
            if [[ ${#PROJETOS_SELECIONADOS[@]} -gt 0 ]]; then
                echo -e "  - ${COLOR_YELLOW}Os projetos selecionados NÃO foram alterados, pois o merge do fork não terminou.${COLOR_RESET}"
                echo "    Rode o script de novo depois de resolver o merge para prepará-los."
            fi
        fi
    fi
}

# Maior de duas versões ("v5.0.40", "v5.1.15"), pela ordem de versão (sort -V)
maior_versao() { printf '%s\n%s\n' "$1" "$2" | sort -V | tail -n1; }

show_diferencas_versoes() {
    # Compara (ver diferencas_versoes_nfe.py):
    #  1. a versão da branch anterior com a da branch atual. Versão de uma branch = última
    #     tag vX.Y.Z contida nela; branch anterior = a branch nfe_XXXX (local ou do fork no
    #     GitHub) com a maior versão abaixo da atual. Sem branch anterior: a tag anterior;
    #  2. se a Fincatto já publicou versão mais nova: a versão da branch atual com a última.
    # Usa as tags baixadas no fetch inicial; sem python, só avisa.
    if ! tem_python || [[ ! -f "${DIFERENCAS_GERADOR}" ]]; then
        echo -e "  - ${COLOR_YELLOW}python 3.8+ ou diferencas_versoes_nfe.py não encontrado: sem a comparação entre versões.${COLOR_RESET}"
        return 0
    fi
    local BRANCH ATUAL ANTERIOR="" BRANCH_ANT="" ULTIMA B T PARES=()
    BRANCH=$(git rev-parse --abbrev-ref HEAD)
    ATUAL=$(git describe --tags --abbrev=0 --match 'v[0-9]*' HEAD 2> /dev/null) || ATUAL=""
    if [[ -z "${ATUAL}" ]]; then
        echo -e "  - ${COLOR_YELLOW}Não foi possível identificar a versão da branch '${BRANCH}' (nenhuma tag vX.Y.Z nela).${COLOR_RESET}"
        return 0
    fi
    while read -r B; do
        T=$(git describe --tags --abbrev=0 --match 'v[0-9]*' "${B}" 2> /dev/null) || continue
        [[ "${T}" != "${ATUAL}" && "$(maior_versao "${T}" "${ATUAL}")" == "${ATUAL}" ]] || continue
        if [[ -z "${ANTERIOR}" || ( "${T}" != "${ANTERIOR}" && "$(maior_versao "${T}" "${ANTERIOR}")" == "${T}" ) ]]; then
            ANTERIOR="${T}"
            BRANCH_ANT="${B#origin/}"
        fi
    done < <(git for-each-ref --format='%(refname:short)' 'refs/heads/nfe_*' 'refs/remotes/origin/nfe_*')
    if [[ -n "${ANTERIOR}" ]]; then
        PARES+=(--par "${ANTERIOR}" "${ATUAL}" "branch anterior ${BRANCH_ANT} → branch atual ${BRANCH}")
    else
        ANTERIOR=$(git tag -l 'v[0-9]*' --sort=-v:refname | awk -v a="${ATUAL}" 'f { print; exit } $0 == a { f = 1 }')
        [[ -n "${ANTERIOR}" ]] && PARES+=(--par "${ANTERIOR}" "${ATUAL}" "versão publicada anterior → branch atual ${BRANCH}")
    fi
    ULTIMA=$(git tag -l 'v[0-9]*' --sort=-v:refname | head -n1)
    if [[ -n "${ULTIMA}" && "${ULTIMA}" != "${ATUAL}" && "$(maior_versao "${ULTIMA}" "${ATUAL}")" == "${ULTIMA}" ]]; then
        PARES+=(--par "${ATUAL}" "${ULTIMA}" "branch atual ${BRANCH} → última versão publicada pela Fincatto, ainda não aplicada")
    fi
    VERSAO_ATUAL="${ATUAL}"
    VERSAO_ANTERIOR="${ANTERIOR}"
    VERSAO_ULTIMA="${ULTIMA}"
    BRANCH_ANTERIOR="${BRANCH_ANT}"
    [[ ${#PARES[@]} -gt 0 ]] || return 0
    rodar_python "${DIFERENCAS_GERADOR}" --json "${RELATORIO_DIFERENCAS:-}" "${PARES[@]}" || \
        echo -e "  - ${COLOR_YELLOW}Não foi possível comparar as versões.${COLOR_RESET}"
    echo ""
}

show_java_servidores() {
    # Versões do Java: o que a biblioteca exige, esta máquina, últimas publicadas do Corretto e o
    # Java em uso em cada servidor de SERVIDORES_JAVA_DIRS (só leitura). Ver java_servidores.py.
    tem_python && [[ -f "${JAVA_GERADOR}" ]] || return 0
    local OPCOES=(--java-fork "${LOCAL_JAVA_VERSION%%.*}") S
    [[ "${LOCAL_JAVA_VERSION}" == 1.* ]] && OPCOES=(--java-fork "${LOCAL_JAVA_VERSION#1.}")
    [[ -n "${VERSAO_ATUAL:-}" ]] && OPCOES+=(--tag "${VERSAO_ATUAL}")
    [[ -n "${VERSAO_ANTERIOR:-}" ]] && OPCOES+=(--tag-anterior "${VERSAO_ANTERIOR}")
    for S in ${SERVIDORES_JAVA_DIRS[@]+"${SERVIDORES_JAVA_DIRS[@]}"}; do OPCOES+=(--servidor "${S}"); done
    OPCOES+=(--artefato "${BIBLIOTECA_ARTEFATO}")
    [[ ${#SERVIDORES_JAVA_DIRS[@]} -gt 0 ]] && echo "Lendo as versões do Java nos servidores (pastas de rede; pode levar alguns segundos)..."
    rodar_python "${JAVA_GERADOR}" --json "${RELATORIO_JAVA:-}" "${OPCOES[@]}" || \
        echo -e "  - ${COLOR_YELLOW}Não foi possível verificar as versões do Java.${COLOR_RESET}"
    echo ""
}

show_maven_projetos() {
    # Maven: versão desta máquina e última publicada; plugins da biblioteca (Maven mínimo, o que mudou
    # entre as versões); em cada projeto que usa a biblioteca (e seus módulos): Java de compilação,
    # versão da biblioteca e se ela está no ~/.m2 compilada para o Java certo, Maven Wrapper e plugins.
    # Só leitura (ver maven_projetos.py).
    tem_python && [[ -f "${MAVEN_GERADOR}" ]] || return 0
    local OPCOES=(--java-fork "${LOCAL_JAVA_VERSION%%.*}") I
    [[ "${LOCAL_JAVA_VERSION}" == 1.* ]] && OPCOES=(--java-fork "${LOCAL_JAVA_VERSION#1.}")
    [[ -n "${VERSAO_ATUAL:-}" ]] && OPCOES+=(--tag "${VERSAO_ATUAL}")
    [[ -n "${VERSAO_ANTERIOR:-}" ]] && OPCOES+=(--tag-anterior "${VERSAO_ANTERIOR}")
    [[ -n "${VERSAO_ULTIMA:-}" ]] && OPCOES+=(--tag-ultima "${VERSAO_ULTIMA}")
    [[ -n "${BRANCH_ANTERIOR:-}" ]] && OPCOES+=(--branch-anterior "${BRANCH_ANTERIOR}")
    OPCOES+=(--branch "$(git rev-parse --abbrev-ref HEAD)")
    OPCOES+=(--artefato "${BIBLIOTECA_ARTEFATO}" --grupos "$(echo ${NFE_GROUP_IDS} | tr ' ' ',')" --upstream "${UPSTREAM_NOME}")
    descobrir_projetos
    for I in ${PROJ_DIR[@]+"${!PROJ_DIR[@]}"}; do OPCOES+=(--projeto "${PROJ_DIR[$I]}"); done
    rodar_python "${MAVEN_GERADOR}" --json "${RELATORIO_MAVEN:-}" "${OPCOES[@]}" || \
        echo -e "  - ${COLOR_YELLOW}Não foi possível verificar o Maven.${COLOR_RESET}"
    echo ""
}

show_danfe_layouts() {
    # Layouts do DANFE NF-e (danfe*.jrxml/.jasper) dos projetos em PROJETOS_BASE_DIR x campos exigidos
    # pelas Notas Técnicas de DANFE. Só leitura (ver danfe_layouts_nfe.py); a alteração é feita por
    # atualizar_danfe_projeto, depois da confirmação.
    tem_python && [[ -f "${DANFE_GERADOR}" ]] || return 0
    echo "Comparando os layouts do DANFE dos projetos com as Notas Técnicas..."
    rodar_python "${DANFE_GERADOR}" --base "${PROJETOS_BASE_DIR}" --nt-url "${NT_PORTAL_URL}" \
        --meses "${NT_MESES}" --json "${RELATORIO_DANFE:-}" || \
        echo -e "  - ${COLOR_YELLOW}Não foi possível verificar os layouts do DANFE.${COLOR_RESET}"
    echo ""
}

show_banco_dados() {
    # Orientações para o banco (pacote Oracle que monta o XML da NF-e): campos por Nota Técnica, tags novas
    # do schema entre a versão da branch e a última (ou a anterior e a da branch, se já está na última) e
    # consultas SQL. Não acessa o banco (ver banco_dados_nfe.py).
    tem_python && [[ -f "${BANCO_GERADOR}" ]] || return 0
    local OPCOES=() DE="${VERSAO_ATUAL:-}" PARA="${VERSAO_ULTIMA:-}"
    if [[ -z "${PARA}" || "$(maior_versao "${DE}" "${PARA}")" == "${DE}" ]]; then
        DE="${VERSAO_ANTERIOR:-}"
        PARA="${VERSAO_ATUAL:-}"
    fi
    [[ -n "${DE}" && -n "${PARA}" ]] && OPCOES+=(--de "${DE}" --para "${PARA}")
    rodar_python "${BANCO_GERADOR}" --config "${BANCO_CONFIG}" \
        --json "${RELATORIO_BANCO:-}" ${OPCOES[@]+"${OPCOES[@]}"} || \
        echo -e "  - ${COLOR_YELLOW}Não foi possível montar as orientações para o banco de dados.${COLOR_RESET}"
    echo ""
}

show_cronograma_nts() {
    # Junta, em um só lugar, o que as páginas oficiais mostram separado. A saída vai do
    # mais antigo (em cima) para o mais recente (embaixo):
    #  1. Notas Técnicas da NF-e/NFC-e publicadas nos últimos NT_MESES meses (Portal
    #     Nacional da NF-e), com nome, data de publicação, assunto e link do PDF, e a
    #     situação de cada uma na biblioteca: citada em commit da sua branch, no
    #     upstream (versão nova ou ainda sem release) ou em Pull Request aberto.
    #     As datas do cronograma do ano atual entram nessa mesma lista, na posição da data.
    #  2. Datas do cronograma da Reforma Tributária dos anos seguintes (página da Receita
    #     Federal), separadas por ano. Só os documentos em CRONOGRAMA_FILTRO.
    # A busca nos commits é pelo número da NT (ex.: "NT 2026.008") nas mensagens: uma
    # NT implementada sem o número na mensagem aparece como "não citada".
    # Requer curl e python3. Sem conexão, avisa e segue.
    echo -e "${COLOR_BLUE}Consultando o cronograma da Reforma Tributária e as Notas Técnicas da NF-e...${COLOR_RESET}"
    if ! command -v curl > /dev/null 2>&1 || ! tem_python; then
        echo -e "  - ${COLOR_YELLOW}curl/python 3.8+ não encontrados — não foi possível montar o cronograma.${COLOR_RESET}"
        echo ""
        return
    fi

    local TMP REPO_PATH
    TMP=$(mktemp -d)
    # O Portal da NF-e exige cookie de sessão (redireciona até aceitar o cookie)
    curl -sfL --max-time 30 -A 'Mozilla/5.0' -o "${TMP}/cronograma.html" "${CRONOGRAMA_URL}" || true
    curl -sfL --max-time 30 -A 'Mozilla/5.0' -c "${TMP}/cookies" -b "${TMP}/cookies" \
        -o "${TMP}/nts.html" "${NT_PORTAL_URL}" || true
    REPO_PATH=$(echo "${UPSTREAM_REPO_URL}" | sed -E 's|^https://github.com/||; s|\.git$||')
    curl -sfL --max-time 15 -H "Accept: application/vnd.github+json" \
        -o "${TMP}/prs.json" "https://api.github.com/repos/${REPO_PATH}/pulls?state=open&per_page=100" || true

    rodar_python - "${TMP}" "${CRONOGRAMA_URL}" "${CRONOGRAMA_FILTRO}" "${CRONOGRAMA_DIAS_ANTERIORES}" \
        "${NT_PORTAL_URL}" "${NT_MESES}" "${UPSTREAM_REMOTE}/${UPSTREAM_BRANCH}" "${RELATORIO_JSON:-}" <<'PYTHON' || \
        echo -e "  - ${COLOR_YELLOW}Não foi possível montar o cronograma (erro ao ler as páginas).${COLOR_RESET}"
import datetime, html, json, os, re, subprocess, sys, urllib.parse

tmp, crono_url, filtro, dias_ant, nt_url, meses, upstream_ref, json_saida = sys.argv[1:9]
dias_ant, meses = int(dias_ant), int(meses)
AZUL, VERDE, AMARELO, VERMELHO, CINZA, RESET = ("\033[0;34m", "\033[0;32m", "\033[1;33m",
                                                "\033[0;31m", "\033[0;90m", "\033[0m")
hoje = datetime.date.today()
COR_NOME = {VERDE: "ok", AMARELO: "aviso", VERMELHO: "erro"}
# Mesmos dados da saída do terminal, estruturados para o relatório HTML (ver relatorio_html_nfe.py)
dados = {"gerado_em": datetime.datetime.now().isoformat(timespec="seconds"), "ano": hoje.year,
         "nt_url": nt_url, "crono_url": crono_url, "filtro": filtro, "meses": meses,
         "nts": [], "eventos": [], "avisos": []}

def ler(nome):
    try:
        with open(os.path.join(tmp, nome), encoding="utf-8", errors="replace") as f:
            return f.read()
    except OSError:
        return ""

def texto(fragmento):
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", fragmento))).strip()

def data_br(d):
    return d.strftime("%d/%m/%Y")

# ------------------------------------------------------- 1. Notas Técnicas da NF-e
def git_log(intervalo):
    try:
        saida = subprocess.run(["git", "log", "--format=%h%x09%s", intervalo], capture_output=True,
                               text=True, check=True).stdout
    except (OSError, subprocess.CalledProcessError):
        return []
    return [l.split("\t", 1) for l in saida.splitlines() if "\t" in l]

def primeira_tag(commit):
    try:
        saida = subprocess.run(["git", "tag", "--contains", commit, "--sort=v:refname", "v*"],
                               capture_output=True, text=True, check=True).stdout.split()
    except (OSError, subprocess.CalledProcessError):
        return ""
    return saida[0] if saida else ""

def versao(txt):
    # "v1.02", "v.1.11", "Versão 1.50", "v103" -> (1, 2) / (1, 11) / (1, 50) / (1, 3)
    m = re.search(r'(?i)(?:(?<![a-z])v|vers[aã]o)\.?\s*(\d+)(?:\.(\d+))?', txt)
    if not m:
        return None
    maior, menor = m.group(1), m.group(2)
    if menor is None:
        if len(maior) == 3:
            maior, menor = maior[0], maior[1:]
        else:
            menor = "0"
    return (int(maior), int(menor))

def fmt_versao(v):
    return f"v{v[0]}.{v[1]:02d}" if v else ""

# Mensagens de CT-e/MDF-e etc. usam a mesma numeração de NT: ignora as que não citam NF-e/NFC-e
OUTRO_DOC = re.compile(r'(?i)\bc-?te\b|\bcte[_ ]|mdf-?e|\bbp-?e\b|nf3e|nfcom|dc-?e\b|gtv-?e')
NFE_DOC = re.compile(r'(?i)\bnfc?-?e\b')

def cita(numero, mensagem):
    ano, seq = numero.split(".")
    m = re.search(rf'(?<!\d){ano}[._\s-]?{seq}(?!\d)', mensagem)
    if not m:
        return None
    if OUTRO_DOC.search(mensagem) and not NFE_DOC.search(mensagem):
        return None
    return versao(mensagem[m.end():m.end() + 30]) or ()

commits_locais = git_log("HEAD")
commits_upstream = git_log(f"HEAD..{upstream_ref}")
# Data de cada commit do upstream (para saber se é anterior à publicação da versão da NT)
try:
    datas_upstream = dict(l.split("\t", 1) for l in subprocess.run(
        ["git", "log", "--format=%h%x09%cs", f"HEAD..{upstream_ref}"], capture_output=True, text=True,
        check=True).stdout.splitlines() if "\t" in l)
except (OSError, subprocess.CalledProcessError):
    datas_upstream = {}

def nome_no_portal(link):
    """Nome original do PDF da NT (Content-Disposition), sem baixar o arquivo (só cabeçalhos)."""
    cookies = os.path.join(tmp, "cookies_nome")
    try:
        cab = subprocess.run(["curl", "-sIL", "--max-time", "20", "-A", "Mozilla/5.0", "-c", cookies,
                              "-b", cookies, link], capture_output=True, check=True).stdout.decode("latin-1")
    except (OSError, subprocess.CalledProcessError):
        return ""
    m = re.findall(r'(?im)^content-disposition:.*?filename="?([^";\r\n]+)"?', cab)
    nome = m[-1].strip() if m else ""
    try:   # nomes com acento chegam como latin-1
        nome = nome.encode("latin-1").decode("utf-8")
    except (UnicodeEncodeError, UnicodeDecodeError):
        pass
    return os.path.basename(nome)

def salvar_como(link, v_portal, publicada, novos):
    """Nome sugerido para salvar o PDF de uma NT que vem na próxima atualização (HEAD..upstream):
    "<commit mais recente>-PR<n>-PR<n>-<nome original>-ok.pdf", ou "-pendente-vX.YY" em vez de
    "-ok" quando os commits citam versão anterior à do portal ou, sem versão citada, são todos
    anteriores à publicação desta versão. NT não citada nesses commits: None (fica o nome original).
    """
    if not novos:
        return None
    prs = sorted({int(n) for _, s, _ in novos for n in re.findall(r"\(#(\d+)\)", s)})
    citadas = [c for _, _, c in novos if c]
    if v_portal and citadas:
        pendente = max(citadas) < v_portal
    elif v_portal:
        pendente = all((d := datas_upstream.get(h, "")) and d < publicada.isoformat() for h, _, _ in novos)
    else:
        pendente = False
    raiz, ext = os.path.splitext(nome_no_portal(link) or "<nome do portal>.pdf")
    sufixo = f"-pendente-{fmt_versao(v_portal)}" if pendente else "-ok"
    return novos[0][0] + "".join(f"-PR{n}" for n in prs) + f"-{raiz}{sufixo}{ext or '.pdf'}"
try:
    prs = json.loads(ler("prs.json") or "null")
except ValueError:
    prs = None

print()
print(f"{AZUL}  --- Notas Técnicas da NF-e/NFC-e com revisão nos últimos {meses} meses (Portal Nacional da NF-e)"
      f" e cronograma de {hoje.year} ---{RESET}")
print(f"    Fonte das NTs: {nt_url}")
print(f"    Fonte do cronograma: {crono_url}")
pagina = ler("nts.html")
itens = re.findall(r'<a target="_blank" href="(exibirArquivo\.aspx\?conteudo=[^"]+)">'
                   r'<span class="tituloConteudo">(.*?)</span></a><br />(.*?)<br />', pagina, re.S)
if not itens:
    print(f"    {AMARELO}(Não foi possível ler as Notas Técnicas — sem conexão ou a página mudou de formato.){RESET}")
    dados["avisos"].append("Não foi possível ler as Notas Técnicas — sem conexão ou a página mudou de formato.")
limite = hoje - datetime.timedelta(days=round(meses * 30.44))
nts = []
for href, titulo, assunto in itens:
    titulo = texto(titulo)
    num = re.search(r'(\d{4})\.(\d{3})', titulo)
    pub = re.search(r'Publicada em (\d{2})/(\d{2})/(\d{4})', titulo)
    if not num or not pub:
        continue
    publicada = datetime.date(int(pub.group(3)), int(pub.group(2)), int(pub.group(1)))
    if publicada < limite:
        continue
    numero = f"{num.group(1)}.{num.group(2)}"
    v = versao(titulo[num.end():])
    nome = ("NT Conjunta " if "Conjunta" in titulo else "NT ") + numero + (f" {fmt_versao(v)}" if v else "")
    # O link do portal tem "+" do base64 que chega como espaço: reconstrói e codifica
    valor = href.split("conteudo=", 1)[1].replace(" ", "+")
    link = "https://www.nfe.fazenda.gov.br/portal/exibirArquivo.aspx?conteudo=" + urllib.parse.quote(valor, safe="")
    nts.append((publicada, nome, numero, v, texto(assunto), link))

# O portal lista cada revisão da NT: fica só a mais recente de cada número
recentes = {}
for nt in nts:
    chave = (nt[1].startswith("NT Conjunta"), nt[2])
    if chave not in recentes or (nt[0], nt[3] or ()) > (recentes[chave][0], recentes[chave][3] or ()):
        recentes[chave] = nt
nts = list(recentes.values())

# Cada NT vira um bloco de linhas (exibido depois, junto com o cronograma do ano atual)
blocos_nt = []
for publicada, nome, numero, v_portal, assunto, link in sorted(nts, key=lambda n: (n[0], n[2])):
    situacoes = []
    sits = []      # as mesmas situações, para o relatório HTML: (tipo, texto)
    maiores = []   # maior versão citada em cada lugar (branch, upstream, PR)

    def situacao(cor, txt, tipo):
        situacoes.append(f"{cor}{txt}{RESET}")
        sits.append({"cor": COR_NOME[cor], "tipo": tipo, "texto": txt})

    def resumo(achados):
        # achados: [(commit/PR, versão citada)] -> "#1222 cita v1.00" e a maior versão citada
        versoes = [x[1] for x in achados if x[1]]
        maior = max(versoes) if versoes else None
        # Em ordem crescente (mais antigo primeiro); com mais de 3, mostra os 3 mais recentes
        def ordem(ref):
            return (0, int(ref[1:]), "") if re.fullmatch(r"#\d+", ref) else (1, 0, ref)
        nomes = sorted(dict.fromkeys(x[0] for x in achados), key=ordem)
        refs = ("... " if len(nomes) > 3 else "") + ", ".join(nomes[-3:])
        return refs + (f" cita {fmt_versao(maior)}" if maior else ""), maior

    def pr_do_commit(h, msg):
        m = re.search(r'\(#(\d+)\)\s*$', msg)
        return f"#{m.group(1)}" if m else h

    local = [(pr_do_commit(h, s), c) for h, s in commits_locais if (c := cita(numero, s)) is not None]
    if local:
        txt, maior = resumo(local)
        maiores.append(maior)
        cor = AMARELO if (maior and v_portal and maior < v_portal) else VERDE
        situacao(cor, f"✔ na sua branch ({txt})", "branch")
    novos = [(h, s, c) for h, s in commits_upstream if (c := cita(numero, s)) is not None]
    nome_sugerido = salvar_como(link, v_portal, publicada, novos)
    if novos:
        tag = primeira_tag(novos[-1][0])
        onde = f"em versão nova, a partir da {tag}" if tag else "no master do upstream, ainda sem release"
        txt, maior = resumo([(pr_do_commit(h, s), c) for h, s, c in novos])
        maiores.append(maior)
        situacao(AMARELO, f"⬆ {onde} ({txt})", "upstream")
    if isinstance(prs, list):
        abertos = [(f"#{p['number']}", c) for p in prs
                   if (c := cita(numero, p.get("title", ""))) is not None]
        if abertos:
            txt, maior = resumo(abertos)
            maiores.append(maior)
            situacao(AMARELO, f"⏳ em Pull Request aberto ({txt})", "pr")
    if not situacoes:
        situacao(VERMELHO, "✖ não citada em commits nem em Pull Requests abertos", "nao_citada")
    # Avisa quando nenhum commit/PR cita a versão atual da NT publicada no portal
    if v_portal and maiores and all(m and m < v_portal for m in maiores):
        situacao(AMARELO, f"portal já está na {fmt_versao(v_portal)}", "versao_nova")

    blocos_nt.append((publicada, numero, [
        f"    {data_br(publicada)}  {nome}   " + "; ".join(situacoes),
        f"                {CINZA}{assunto}{RESET}",
        f"                Página:   {nt_url}",
        f"                Download: {link}",
    ] + ([f"                Salvar como: {nome_sugerido}"] if nome_sugerido else [])))
    dados["nts"].append({"data": publicada.isoformat(), "nome": nome, "numero": numero,
                         "conjunta": nome.startswith("NT Conjunta"), "versao": fmt_versao(v_portal),
                         "assunto": assunto, "pagina": nt_url, "download": link, "situacoes": sits,
                         "salvar_como": nome_sugerido})

# ---------------------------------------------------------------- 2. Cronograma
# Monta cada data do cronograma como um bloco de linhas: (data, [linhas])
pagina = ler("cronograma.html")
secoes = list(re.finditer(r'<section class="rtc-phase" id="rtc-(\d{4})-(\d{2})-(\d{2})".*?</section>',
                          pagina, re.S))
eventos = []
for sec in secoes:
    data = datetime.date(*map(int, sec.groups()))
    if (hoje - data).days > dias_ant:
        continue
    bloco = sec.group(0)
    titulo = re.search(r'<h3[^>]*>\s*<span>(.*?)</span>', bloco, re.S)
    titulo = texto(titulo.group(1)) if titulo else ""
    linhas = []
    for tr in re.findall(r'<tr role="row">(.*?)</tr>', bloco, re.S):
        th = re.search(r'<th scope="row".*?</th>', tr, re.S)
        tds = re.findall(r'<td.*?</td>', tr, re.S)
        if not th or not tds:
            continue
        nome = texto(re.search(r'<strong>(.*?)</strong>', th.group(0), re.S).group(1))
        completo = re.search(r'class="rtc-fullname">(.*?)</span>', th.group(0), re.S)
        completo = texto(completo.group(1)) if completo else ""
        if filtro and not re.search(filtro, nome + " " + completo):
            continue
        leiaute = tds[-1]
        situacao = re.search(r'class="rtc-status">(.*?)</span>', leiaute, re.S)
        if situacao:
            situacao = texto(situacao.group(1))
        else:
            # Sem o selo "Publicado": usa o texto da célula sem o rótulo e sem os links
            situacao = texto(re.sub(r'<span class="rtc-mobile-label".*?</span>|<a .*?</a>', "", leiaute, flags=re.S))
        nota = re.search(r'class="rtc-layout-note">(.*?)</span>', leiaute, re.S)
        links = [(texto(t), html.unescape(h)) for h, t in
                 re.findall(r'<a [^>]*href="([^"]+)"[^>]*>(.*?)</a>', leiaute, re.S)]
        linhas.append((nome, completo, situacao, texto(nota.group(1)) if nota else "", links))
    if not linhas:
        continue
    if data < hoje:
        quando = f"{VERDE}(em vigor há {(hoje - data).days} dia(s)){RESET}"
    else:
        quando = f"{AMARELO}(faltam {(data - hoje).days} dia(s)){RESET}"
    saida = [f"    {data_br(data)}  {AZUL}Cronograma RTC:{RESET} {titulo} {quando}",
             # A âncora abre a página da Receita já na seção desta data
             f"      Página: {crono_url}#rtc-{data.isoformat()}"]
    largura = max(len(l[0]) for l in linhas)
    for nome, completo, situacao, nota, links in linhas:
        cor = VERDE if situacao.lower() == "publicado" else AMARELO
        extra = f" {CINZA}({nota}){RESET}" if nota else ""
        saida.append(f"      {nome.ljust(largura)}  {cor}{situacao}{RESET}{extra}")
        saida.append(f"      {' ' * largura}  {CINZA}{completo}{RESET}")
        for t, h in links:
            saida.append(f"      {' ' * largura}  {t}: {h}")
        if not links:
            # A página da Receita não traz link de documentação para este item
            saida.append(f"      {' ' * largura}  {AMARELO}Documentações Técnicas ainda não existem{RESET}")
    eventos.append((data, saida))
    dados["eventos"].append({
        "data": data.isoformat(), "titulo": titulo, "dias": (data - hoje).days,
        "ancora": f"{crono_url}#rtc-{data.isoformat()}",
        "itens": [{"nome": n, "completo": c, "situacao": s, "publicado": s.lower() == "publicado",
                   "nota": nt, "links": [{"texto": t, "url": h} for t, h in lk]}
                  for n, c, s, nt, lk in linhas]})

# ------------------------------------------------------------ 3. Exibição
# Ano atual: Notas Técnicas e datas do cronograma juntas, em ordem de data (mais antiga
# em cima). Anos seguintes: só as datas do cronograma, separadas por ano.
linha_do_tempo = [(d, 0, n, l) for d, n, l in blocos_nt] + \
                 [(d, 1, "", l) for d, l in eventos if d.year <= hoje.year]
for _, _, _, linhas in sorted(linha_do_tempo, key=lambda b: b[:3]):
    print()
    print("\n".join(linhas))
if not secoes:
    print()
    print(f"    {AMARELO}(Não foi possível ler o cronograma — sem conexão ou a página mudou de formato.){RESET}")
    print(f"    Fonte do cronograma: {crono_url}")
    dados["avisos"].append("Não foi possível ler o cronograma — sem conexão ou a página mudou de formato.")

print()
print(f"    {CINZA}Datas de homologação/produção de cada NT ficam no próprio PDF (seção de cronograma da NT).{RESET}")
print(f"    {CINZA}\"Não citada\" quer dizer que o número da NT não aparece nas mensagens; confira o PDF e o código.{RESET}")

futuros = sorted((e for e in eventos if e[0].year > hoje.year), key=lambda e: e[0])
if secoes:
    print()
    print(f"{AZUL}  --- Cronograma da Reforma Tributária (Receita Federal): próximas datas ---{RESET}")
    print(f"    Fonte: {crono_url}")
    if not futuros:
        print(f"    (Nenhuma data a partir de {hoje.year + 1} para: {filtro or 'todos os documentos'}.)")
    ano_exibido = None
    for data, linhas in futuros:
        if data.year != ano_exibido:
            ano_exibido = data.year
            print()
            print(f"{AZUL}    ── {ano_exibido} ──{RESET}")
        print()
        print("\n".join(linhas))

if json_saida:
    with open(json_saida, "w", encoding="utf-8") as f:
        json.dump(dados, f, ensure_ascii=False)
PYTHON
    rm -rf "${TMP}"
    echo ""
}

check_java_config() {
    echo -e "${COLOR_BLUE}Verificando configuração Java e xmlsec no pom.xml...${COLOR_RESET}"
    POM_FILE="pom.xml"
    JAVA_VERSION=$(grep -E '<java.version>.*</java.version>' "$POM_FILE" | sed -E 's/.*<java.version>(.*)<\/java.version>.*/\1/')
    XMLSEC_VERSION=$(grep -A1 '<artifactId>xmlsec</artifactId>' "$POM_FILE" | grep '<version>' | sed -E 's/.*<version>(.*)<\/version>.*/\1/')

    if [[ "$JAVA_VERSION" == "1.8" ]] && grep -q '<release>${java.version}</release>' "$POM_FILE"; then
        echo -e "  - ${COLOR_RED}pom.xml: java.version=1.8 com <release>: o javac não aceita '--release 1.8' e a compilação falha.${COLOR_RESET}"
        echo "    Recomendação: troque para <java.version>8</java.version> no pom.xml."
    elif [[ "$JAVA_VERSION" =~ ^(1\.)?8$ && "$XMLSEC_VERSION" == "3.0.6" ]]; then
        echo -e "  - ${COLOR_GREEN}pom.xml: java.version=${JAVA_VERSION}, xmlsec.version=${XMLSEC_VERSION} (OK - Compatível com Java 8 e configurações atuais).${COLOR_RESET}"
    elif [[ "$JAVA_VERSION" =~ ^(1\.)?8$ && "$XMLSEC_VERSION" == "2.3.4" ]]; then
        echo -e "  - ${COLOR_YELLOW}pom.xml: java.version=${JAVA_VERSION}, xmlsec.version=${XMLSEC_VERSION} (OK - Compatível com Java 8, versão segura do xmlsec).${COLOR_RESET}"
    else
        echo -e "  - ${COLOR_RED}pom.xml: java.version=${JAVA_VERSION}, xmlsec.version=${XMLSEC_VERSION} (ATENÇÃO: As versões podem não ser compatíveis com Java 8).${COLOR_RESET}"
    fi
    echo ""
}

# --- Início do Script ---
MODO="sincronizacao"
SEM_RELATORIO=0
for ARG in "$@"; do
    case "$ARG" in
        --cronograma) MODO="cronograma" ;;
        --sem-relatorio) SEM_RELATORIO=1 ;;
        *) echo -e "${COLOR_RED}Opção desconhecida: ${ARG}${COLOR_RESET}"
           echo "Uso: $0 [--cronograma] [--sem-relatorio]"
           exit 1 ;;
    esac
done
# Só roda no fork da biblioteca certa (o script pode estar numa pasta junto com o da outra biblioteca)
ARTEFATO_FORK=$(awk '/<parent>/{p=1} /<\/parent>/{p=0; next} !p && match($0, /<artifactId>[^<]*<\/artifactId>/) {
    print substr($0, RSTART + 12, RLENGTH - 25); exit }' "${FORK_DIR}/pom.xml" 2> /dev/null || true)
if [[ "${ARTEFATO_FORK}" != "${BIBLIOTECA_ARTEFATO}" ]]; then
    echo -e "${COLOR_RED}Este script é do fork da biblioteca '${BIBLIOTECA_ARTEFATO}', mas a pasta atual (${FORK_DIR}) é de '${ARTEFATO_FORK:-sem pom.xml}'.${COLOR_RESET}"
    echo "Rode-o na raiz do fork certo (ou use o script da outra biblioteca). Nada foi alterado."
    exit 1
fi
[[ "${SEM_RELATORIO}" == "1" ]] || start_relatorio

echo -e "${COLOR_BLUE}===================================================================${COLOR_RESET}"
echo -e "${COLOR_BLUE} Verificador de Sincronização do Fork Fincatto NFe ${COLOR_RESET}"
echo -e "${COLOR_BLUE}===================================================================${COLOR_RESET}"
echo ""

# --- 1. Verifica e configura o remote 'upstream' ---
if ! git remote | grep -q "^${UPSTREAM_REMOTE}$"; then
    echo -e "${COLOR_YELLOW}Configurando o repositório original (upstream) pela primeira vez...${COLOR_RESET}"
    git remote add ${UPSTREAM_REMOTE} ${UPSTREAM_REPO_URL}
    echo -e "${COLOR_GREEN}Repositório '${UPSTREAM_REMOTE}' adicionado com sucesso.${COLOR_RESET}"
    echo ""
fi

# --- 2. Busca as atualizações de todos os remotes ---
echo "Buscando as atualizações mais recentes do seu fork (origin) e do original (upstream)..."
git fetch origin
git fetch --tags ${UPSTREAM_REMOTE}
echo "Busca concluída."
echo ""

# --- Diferenças entre a versão anterior e a atual, versões do Java, Maven, layouts do DANFE e banco (nos dois modos) ---
show_diferencas_versoes
show_java_servidores
show_maven_projetos
show_danfe_layouts
show_banco_dados

# --- Cronograma da Reforma Tributária e Notas Técnicas ---
# Só com --cronograma; a execução normal (sem argumentos) não faz esse levantamento
if [[ "${MODO}" == "cronograma" ]]; then
    show_cronograma_nts
    exit 0
fi

# --- 3. Verificação da última versão da NF-e ---
check_latest_nfe_version

# --- 4. Verificação do pom.xml ---
check_java_config

# --- 5. Comparações de Sincronização ---
CURRENT_BRANCH=$(git rev-parse --abbrev-ref HEAD)

echo -e "${COLOR_BLUE}--- Status do seu Fork no GitHub (origin/${CURRENT_BRANCH}) vs. Fincatto Original (upstream/${UPSTREAM_BRANCH}) ---${COLOR_RESET}"
# Se a branch atual ainda não existe no GitHub (recém-criada), avisa e encerra
if ! git show-ref --verify --quiet "refs/remotes/origin/${CURRENT_BRANCH}"; then
    echo -e "${COLOR_YELLOW}⚠️ A branch '${CURRENT_BRANCH}' ainda não existe no seu fork do GitHub.${COLOR_RESET}"
    echo "   Recomendação: Envie-a com 'git push -u origin ${CURRENT_BRANCH}' e rode este script novamente."
    echo ""
    echo -e "${COLOR_BLUE}===================================================================${COLOR_RESET}"
    echo "Verificação de Sincronização Concluída."
    echo -e "${COLOR_BLUE}===================================================================${COLOR_RESET}"
    exit 0
fi

# Compara sua branch de trabalho remota (no seu fork do GitHub) com a master do upstream
COMMITS_BEHIND_UPSTREAM=$(git rev-list --right-only --count origin/${CURRENT_BRANCH}...${UPSTREAM_REMOTE}/${UPSTREAM_BRANCH})
COMMITS_AHEAD_UPSTREAM=$(git rev-list --left-only --count origin/${CURRENT_BRANCH}...${UPSTREAM_REMOTE}/${UPSTREAM_BRANCH})

if [ "$COMMITS_BEHIND_UPSTREAM" -gt 0 ]; then
    echo -e "${COLOR_YELLOW}⚠️ Seu fork no GitHub (origin/${CURRENT_BRANCH}) está ${COMMITS_BEHIND_UPSTREAM} commit(s) ATRÁS do repositório original da Fincatto (upstream/${UPSTREAM_BRANCH}).${COLOR_RESET}"
    echo "   Recomendação: Vá para a página do seu fork no GitHub e use o botão 'Sync fork' para atualizar."
elif [ "$COMMITS_AHEAD_UPSTREAM" -gt 0 ]; then
    echo -e "${COLOR_GREEN}👍 Seu fork no GitHub (origin/${CURRENT_BRANCH}) tem ${COMMITS_AHEAD_UPSTREAM} commit(s) que não estão no original (OK).${COLOR_RESET}"
else
    echo -e "${COLOR_GREEN}🎉 Seu fork no GitHub (origin/${CURRENT_BRANCH}) está sincronizado com o repositório original.${COLOR_RESET}"
fi
echo ""

echo -e "${COLOR_BLUE}--- Status da sua Branch Local (${CURRENT_BRANCH}) vs. seu Fork no GitHub (origin/${CURRENT_BRANCH}) ---${COLOR_RESET}"
# Compara sua branch de trabalho local com a branch de trabalho remota no seu fork
COMMITS_BEHIND_ORIGIN=$(git rev-list --right-only --count ${CURRENT_BRANCH}...origin/${CURRENT_BRANCH})
COMMITS_AHEAD_ORIGIN=$(git rev-list --left-only --count ${CURRENT_BRANCH}...origin/${CURRENT_BRANCH})

if [ "$COMMITS_BEHIND_ORIGIN" -gt 0 ]; then
    echo -e "${COLOR_YELLOW}⚠️ Sua branch local '${CURRENT_BRANCH}' está ${COMMITS_BEHIND_ORIGIN} commit(s) ATRÁS da sua branch remota (origin/${CURRENT_BRANCH}).${COLOR_RESET}"
    echo "   Recomendação: Execute 'git pull origin ${CURRENT_BRANCH}' (ou use o GitHub Desktop) para buscar as últimas alterações."
elif [ "$COMMITS_AHEAD_ORIGIN" -gt 0 ]; then
    echo -e "${COLOR_YELLOW}⬆️ Sua branch local '${CURRENT_BRANCH}' tem ${COMMITS_AHEAD_ORIGIN} commit(s) que ainda não foram enviados para o seu fork no GitHub.${COLOR_RESET}"
    echo "   Recomendação: Execute 'git push origin ${CURRENT_BRANCH}' (ou use o GitHub Desktop) para enviar suas alterações."
else
    echo -e "${COLOR_GREEN}🎉 Sua branch local '${CURRENT_BRANCH}' está sincronizada com seu fork no GitHub.${COLOR_RESET}"
fi
echo ""

echo -e "${COLOR_BLUE}===================================================================${COLOR_RESET}"
echo "Verificação de Sincronização Concluída."
echo -e "${COLOR_BLUE}===================================================================${COLOR_RESET}"
