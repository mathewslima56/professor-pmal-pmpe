import json
import os
import re
import sqlite3
import time
import unicodedata
from datetime import datetime, timedelta

from google import genai
from google.genai import types
from pypdf import PdfReader
import streamlit as st

# ==============================================================================
# CONFIGURAÇÃO DA API KEY (SOMENTE NO CÓDIGO / AMBIENTE — NÃO APARECE NA TELA)
# Se for rodar localmente sem variáveis de ambiente, cole sua chave abaixo:
CHAVE_API_LOCAL = ""
# ==============================================================================

st.set_page_config(
    page_title="Professor IA — Estudos para Concursos",
    page_icon="🎓",
    layout="wide",
)

DB_PATH = "/tmp/memoria_estudos.db"
MODELOS_FALLBACK = [
    "gemini-3.8-flash",
    "gemini-3.5-flash-lite",
    "gemini-2.5-flash",
]
LIMITE_MAX_QUESTOES = 50


# ==============================================================================
# 1. CONEXÃO COM A API, GERADOR DE PDF E BANCO DE DADOS (REVISÃO ESPAÇADA)
# ==============================================================================
def obter_api_key() -> str:
    try:
        if "GEMINI_API_KEY" in st.secrets and st.secrets["GEMINI_API_KEY"].strip():
            return st.secrets["GEMINI_API_KEY"].strip()
    except Exception:
        pass
    env_key = os.getenv("GEMINI_API_KEY", "").strip()
    if env_key:
        return env_key
    return CHAVE_API_LOCAL.strip()


def chamar_gemini(prompt: str, temperatura: float = 0.4, json_mode: bool = False) -> str:
    api_key = obter_api_key()
    if not api_key:
        raise RuntimeError(
            "Chave da API Gemini não configurada. Defina GEMINI_API_KEY em st.secrets, "
            "nas variáveis de ambiente ou na constante CHAVE_API_LOCAL dentro de app_web.py."
        )

    client = genai.Client(api_key=api_key)
    ultimo_erro = None

    config = types.GenerateContentConfig(
        temperature=temperatura,
        response_mime_type="application/json" if json_mode else "text/plain",
    )

    for modelo in MODELOS_FALLBACK:
        for tentativa in range(2):
            try:
                resposta = client.models.generate_content(
                    model=modelo,
                    contents=prompt,
                    config=config,
                )
                if resposta and resposta.text:
                    return resposta.text.strip()
            except Exception as e:
                ultimo_erro = e
                msg = str(e)
                if ("503" in msg or "UNAVAILABLE" in msg or "429" in msg) and tentativa == 0:
                    time.sleep(1.5)
                    continue
                break

    raise RuntimeError(f"Falha ao consultar a IA nos modelos disponíveis: {ultimo_erro}")


def _texto_latin1_seguro(texto: str) -> str:
    substituicoes = {
        "—": "-",
        "–": "-",
        "“": '"',
        "”": '"',
        "‘": "'",
        "’": "'",
        "•": "*",
        "…": "...",
        "✅": "[OK]",
        "❌": "[X]",
        "🎓": "",
        "📚": "",
        "📝": "",
        "🔁": "",
        "🧠": "",
        "🃏": "",
    }
    for k, v in substituicoes.items():
        texto = texto.replace(k, v)
    texto = re.sub(r"\*\*|\*|#|`", "", texto)
    normalizado = unicodedata.normalize("NFKD", texto)
    sem_acentos = "".join(c for c in normalizado if not unicodedata.combining(c))
    return sem_acentos.encode("latin-1", errors="ignore").decode("latin-1")


def _escapar_pdf(texto: str) -> str:
    return texto.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")


def gerar_pdf_aula(titulo: str, subtitulo: str, conteudo_md: str) -> bytes:
    linhas_pdf = []
    cabecalho = [
        _texto_latin1_seguro(titulo)[:85],
        _texto_latin1_seguro(subtitulo)[:105],
        f"Gerado em: {datetime.now().strftime('%d/%m/%Y %H:%M')}",
        "-" * 88,
    ]
    linhas_pdf.extend(cabecalho)

    for paragrafo in conteudo_md.splitlines():
        limpo = _texto_latin1_seguro(paragrafo).strip()
        if not limpo:
            linhas_pdf.append("")
            continue
        palavras = limpo.split()
        atual = ""
        for p in palavras:
            candidato = f"{atual} {p}".strip()
            if len(candidato) <= 88:
                atual = candidato
            else:
                linhas_pdf.append(atual)
                atual = p
        if atual:
            linhas_pdf.append(atual)

    linhas_por_pagina = 46
    paginas_linhas = [
        linhas_pdf[i : i + linhas_por_pagina]
        for i in range(0, max(1, len(linhas_pdf)), linhas_por_pagina)
    ]

    objetos = []

    def add_obj(corpo: str) -> int:
        objetos.append(corpo)
        return len(objetos)

    catalog_id = add_obj("")
    pages_id = add_obj("")
    font_id = add_obj("<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>")

    page_ids = []
    for p_linhas in paginas_linhas:
        stream_parts = ["BT", "/F1 10 Tf", "45 760 Td", "14 TL"]
        for idx_l, linha in enumerate(p_linhas):
            if idx_l == 0:
                stream_parts.append("/F1 13 Tf")
            elif idx_l == 1:
                stream_parts.append("/F1 10 Tf")
            elif idx_l == 2:
                stream_parts.append("/F1 9 Tf")
            elif idx_l == 4:
                stream_parts.append("/F1 10 Tf")
            stream_parts.append(f"({_escapar_pdf(linha)}) Tj")
            stream_parts.append("T*")
        stream_parts.append("ET")
        stream_str = "\n".join(stream_parts)
        stream_bytes = stream_str.encode("latin-1", errors="replace")
        content_id = add_obj(
            f"<< /Length {len(stream_bytes)} >>\nstream\n{stream_str}\nendstream"
        )
        page_id = add_obj(
            f"<< /Type /Page /Parent {pages_id} 0 R /MediaBox [0 0 595 842] "
            f"/Resources << /Font << /F1 {font_id} 0 R >> >> /Contents {content_id} 0 R >>"
        )
        page_ids.append(page_id)

    kids = " ".join(f"{pid} 0 R" for pid in page_ids)
    objetos[pages_id - 1] = (
        f"<< /Type /Pages /Kids [{kids}] /Count {len(page_ids)} >>"
    )
    objetos[catalog_id - 1] = (
        f"<< /Type /Catalog /Pages {pages_id} 0 R >>"
    )

    out = bytearray(b"%PDF-1.4\n")
    offsets = [0]
    for idx_o, obj_corpo in enumerate(objetos, start=1):
        offsets.append(len(out))
        out.extend(f"{idx_o} 0 obj\n{obj_corpo}\nendobj\n".encode("latin-1", errors="replace"))

    xref_pos = len(out)
    out.extend(f"xref\n0 {len(objetos) + 1}\n".encode("latin-1"))
    out.extend(b"0000000000 65535 f \n")
    for off in offsets[1:]:
        out.extend(f"{off:010d} 00000 n \n".encode("latin-1"))

    out.extend(
        f"trailer\n<< /Size {len(objetos) + 1} /Root {catalog_id} 0 R >>\n"
        f"startxref\n{xref_pos}\n%%EOF\n".encode("latin-1")
    )
    return bytes(out)


def init_db():
    conn = sqlite3.connect(DB_PATH)
    cur = conn.cursor()

    cur.execute(
        "SELECT name FROM sqlite_master WHERE type='table' AND name='revisoes'"
    )
    tabela_existe = cur.fetchone() is not None

    if tabela_existe:
        cur.execute("PRAGMA table_info(revisoes)")
        colunas = {row[1] for row in cur.fetchall()}
        if "pergunta" not in colunas:
            cur.execute("DROP TABLE revisoes")
            tabela_existe = False

    sql_create = (
        "CREATE TABLE IF NOT EXISTS revisoes ("
        "id INTEGER PRIMARY KEY AUTOINCREMENT, "
        "banca TEXT NOT NULL DEFAULT 'PMAL (Cebraspe — Certo/Errado)', "
        "topico TEXT NOT NULL DEFAULT 'Geral', "
        "pergunta TEXT NOT NULL, "
        "resposta_correta TEXT NOT NULL DEFAULT '', "
        "explicacao TEXT NOT NULL DEFAULT '', "
        "intervalo_dias INTEGER DEFAULT 1, "
        "proxima_revisao TEXT NOT NULL, "
        "criado_em TEXT NOT NULL"
        ")"
    )
    cur.execute(sql_create)

    if tabela_existe:
        cur.execute("PRAGMA table_info(revisoes)")
        colunas = {row[1] for row in cur.fetchall()}
        migracoes = {
            "banca": (
                "ALTER TABLE revisoes ADD COLUMN banca TEXT NOT NULL DEFAULT "
                "'PMAL (Cebraspe — Certo/Errado)'"
            ),
            "topico": (
                "ALTER TABLE revisoes ADD COLUMN topico TEXT NOT NULL DEFAULT 'Geral'"
            ),
            "resposta_correta": (
                "ALTER TABLE revisoes ADD COLUMN resposta_correta TEXT NOT NULL DEFAULT ''"
            ),
            "explicacao": (
                "ALTER TABLE revisoes ADD COLUMN explicacao TEXT NOT NULL DEFAULT ''"
            ),
            "intervalo_dias": (
                "ALTER TABLE revisoes ADD COLUMN intervalo_dias INTEGER DEFAULT 1"
            ),
            "proxima_revisao": (
                "ALTER TABLE revisoes ADD COLUMN proxima_revisao TEXT NOT NULL DEFAULT '2026-01-01'"
            ),
            "criado_em": (
                "ALTER TABLE revisoes ADD COLUMN criado_em TEXT NOT NULL DEFAULT ''"
            ),
        }
        for col, sql in migracoes.items():
            if col not in colunas:
                cur.execute(sql)

    conn.commit()
    conn.close()


def salvar_revisao(
    banca: str,
    topico: str,
    pergunta: str,
    resposta_correta: str,
    explicacao: str,
):
    conn = sqlite3.connect(DB_PATH)
    cur = conn.cursor()
    agora = datetime.now()
    proxima = (agora + timedelta(days=1)).strftime("%Y-%m-%d")
    sql_insert = (
        "INSERT INTO revisoes ("
        "banca, topico, pergunta, resposta_correta, explicacao, "
        "intervalo_dias, proxima_revisao, criado_em"
        ") VALUES (?, ?, ?, ?, ?, 1, ?, ?)"
    )
    cur.execute(
        sql_insert,
        (
            banca,
            topico,
            pergunta,
            resposta_correta,
            explicacao,
            proxima,
            agora.strftime("%Y-%m-%d %H:%M"),
        ),
    )
    conn.commit()
    conn.close()


def listar_revisoes_pendentes():
    conn = sqlite3.connect(DB_PATH)
    cur = conn.cursor()
    hoje = datetime.now().strftime("%Y-%m-%d")
    sql_select = (
        "SELECT id, banca, topico, pergunta, resposta_correta, explicacao, intervalo_dias, proxima_revisao "
        "FROM revisoes "
        "WHERE proxima_revisao <= ? "
        "ORDER BY proxima_revisao ASC, id ASC"
    )
    cur.execute(sql_select, (hoje,))
    rows = cur.fetchall()
    conn.close()
    return rows


def atualizar_revisao(rev_id: int, novo_intervalo: int):
    conn = sqlite3.connect(DB_PATH)
    cur = conn.cursor()
    proxima = (datetime.now() + timedelta(days=novo_intervalo)).strftime("%Y-%m-%d")
    cur.execute(
        "UPDATE revisoes SET intervalo_dias = ?, proxima_revisao = ? WHERE id = ?",
        (novo_intervalo, proxima, rev_id),
    )
    conn.commit()
    conn.close()


def extrair_texto_pdf(uploaded_file) -> str:
    reader = PdfReader(uploaded_file)
    paginas = []
    for idx, page in enumerate(reader.pages, start=1):
        txt = page.extract_text() or ""
        if txt.strip():
            paginas.append(f"--- Página {idx} ---\n{txt.strip()}")
    return "\n\n".join(paginas)


# ==============================================================================
# 2. ESTADO INICIAL DA SESSÃO
# ==============================================================================
init_db()

defaults = {
    "pdf_nome": None,
    "pdf_texto": "",
    "aula_resposta": "",
    "aula_pergunta_anterior": "",
    "retorno_aluno": "",
    "simulado_questoes": [],
    "simulado_corrigido": False,
    "simulado_banca": "PMAL (Cebraspe — Certo/Errado)",
    "simulado_topico": "",
    "aula_pos_simulado": "",
}
for k, v in defaults.items():
    if k not in st.session_state:
        st.session_state[k] = v


# ==============================================================================
# 3. BARRA LATERAL (CONFIGURAÇÃO DE ESTUDO E MATERIAL PDF)
# ==============================================================================
with st.sidebar:
    st.title("🎓 Painel de Estudos")

    banca_ativa = st.selectbox(
        "Foco / Banca do Concurso",
        [
            "PMAL (Cebraspe — Certo/Errado)",
            "PMPE (Instituto AOCP — Múltipla Escolha)",
        ],
    )

    st.divider()
    st.subheader("📄 Material de Apoio (PDF)")
    arquivo_pdf = st.file_uploader(
        "Enviar apostila, lei ou resumo em PDF", type=["pdf"]
    )

    if arquivo_pdf is not None and arquivo_pdf.name != st.session_state["pdf_nome"]:
        with st.spinner("Lendo páginas do PDF..."):
            texto_extraido = extrair_texto_pdf(arquivo_pdf)
            st.session_state["pdf_nome"] = arquivo_pdf.name
            st.session_state["pdf_texto"] = texto_extraido

    if st.session_state["pdf_nome"]:
        st.success(f"PDF ativo: {st.session_state['pdf_nome']}")
        if st.button("Remover PDF carregado", use_container_width=True):
            st.session_state["pdf_nome"] = None
            st.session_state["pdf_texto"] = ""
            st.rerun()
    else:
        st.info(
            "Nenhum PDF carregado. Você pode estudar por tema livre ou enviar um PDF."
        )

    st.divider()
    pendentes_total = len(listar_revisoes_pendentes())
    st.metric("Revisões pendentes hoje", pendentes_total)


# ==============================================================================
# 4. CABEÇALHO E ABAS PRINCIPAIS
# ==============================================================================
st.title("🎓 Professor IA — Preparação para Concursos")
st.caption(f"Modo ativo: **{banca_ativa}**")

if not obter_api_key():
    st.warning(
        "⚠️ Chave de API não detectada. Para ativar a IA, configure GEMINI_API_KEY "
        "em .streamlit/secrets.toml, nas variáveis de ambiente ou na variável CHAVE_API_LOCAL no topo do app_web.py."
    )

aba_estudos, aba_simulado, aba_revisao = st.tabs(
    [
        "🧠 IA Focada em Estudos",
        "📝 Simulados (Sem Em Branco + Aula + PDF + Anki)",
        "🔁 Revisão Espaçada",
    ]
)


# ==============================================================================
# ABA 1: IA FOCADA EM ESTUDOS (ESTUDO ATIVO E APROFUNDADO)
# ==============================================================================
with aba_estudos:
    st.subheader("Estudo Guiado e Ativo com IA")

    with st.container(border=True):
        col1, col2 = st.columns([2, 1])
        with col1:
            tema_estudo = st.text_input(
                "Qual assunto ou dúvida você quer estudar agora?",
                placeholder="Ex.: Atos Administrativos (requisitos e atributos), Crase, Direitos Humanos...",
            )
        with col2:
            modo_aula = st.selectbox(
                "Abordagem da IA",
                [
                    "Aula completa + Pegadinhas de banca",
                    "Esquema visual / Mapa mental em texto",
                    "Destrinchar exceções e casos difíceis",
                    "Explicar trecho do PDF carregado",
                ],
            )

        col_btn1, col_btn2 = st.columns([1, 1])
        gerar_aula = col_btn1.button(
            "Estudar agora com IA", type="primary", use_container_width=True
        )
        limpar_aula = col_btn2.button(
            "Nova aula / Limpar tela", use_container_width=True
        )

        if limpar_aula:
            st.session_state["aula_resposta"] = ""
            st.session_state["aula_pergunta_anterior"] = ""
            st.session_state["retorno_aluno"] = ""
            st.rerun()

        if gerar_aula:
            if not tema_estudo.strip() and not st.session_state["pdf_texto"]:
                st.error("Digite um tema ou carregue um PDF na barra lateral.")
            else:
                contexto_pdf = ""
                if st.session_state["pdf_texto"]:
                    contexto_pdf = (
                        "\n\nMATERIAL DO PDF DO ALUNO (trecho):\n"
                        f"{st.session_state['pdf_texto'][:14000]}"
                    )

                prompt_aula = (
                    f"Você é um professor especialista em concursos policiais, focado em {banca_ativa}.\n"
                    "Seu objetivo é ensinar com profundidade e clareza, evitando resumos rasos.\n\n"
                    f"Modo escolhido: {modo_aula}\n"
                    f"Tema/Pedido do aluno: {tema_estudo or 'Explicar os pontos principais do PDF enviado'}\n"
                    f"{contexto_pdf}\n\n"
                    "Estruture sua resposta em português do Brasil com:\n"
                    "1. Explicação lógica e direta (como o assunto realmente funciona).\n"
                    "2. Exemplos práticos aplicados à prova.\n"
                    f"3. Exceções e pegadinhas clássicas da banca ({banca_ativa}).\n"
                    "4. Pergunta de checagem ativa: ao final, faça 1 pergunta curta para o aluno responder com as próprias palavras e testar se entendeu."
                )
                with st.spinner("Preparando aula aprofundada..."):
                    try:
                        resp = chamar_gemini(prompt_aula, temperatura=0.35)
                        st.session_state["aula_resposta"] = resp
                        st.session_state["aula_pergunta_anterior"] = (
                            tema_estudo or "Estudo do PDF"
                        )
                        st.session_state["retorno_aluno"] = ""
                    except Exception as err:
                        st.error(str(err))

    if st.session_state["aula_resposta"]:
        with st.container(border=True):
            st.markdown("### 📚 Explicação do Professor IA")
            st.markdown(st.session_state["aula_resposta"])
            pdf_aula_bytes = gerar_pdf_aula(
                titulo=f"Aula - {st.session_state['aula_pergunta_anterior'] or 'Estudo'}",
                subtitulo=f"Banca: {banca_ativa}",
                conteudo_md=st.session_state["aula_resposta"],
            )
            st.download_button(
                label="📄 Baixar esta aula em PDF",
                data=pdf_aula_bytes,
                file_name=f"aula_{datetime.now().strftime('%Y%m%d_%H%M')}.pdf",
                mime="application/pdf",
                use_container_width=True,
                key="btn_pdf_aula_estudos",
            )

        with st.container(border=True):
            st.markdown("### ✍️ Sua vez (Estudo Ativo)")
            resposta_escrita = st.text_area(
                "Responda à pergunta de checagem ou explique o que entendeu com suas palavras:",
                height=120,
                key="input_estudo_ativo",
            )
            if st.button(
                "Enviar minha explicação para o Professor corrigir",
                use_container_width=True,
            ):
                if not resposta_escrita.strip():
                    st.warning("Escreva sua resposta antes de enviar.")
                else:
                    prompt_feedback = (
                        f"Você é um professor de concursos ({banca_ativa}).\n"
                        f"Aula dada anteriormente:\n{st.session_state['aula_resposta']}\n\n"
                        f'O aluno escreveu a seguinte explicação/resposta:\n"{resposta_escrita}"\n\n'
                        "Avalie de forma objetiva e encorajadora:\n"
                        "1. O que está correto no raciocínio do aluno.\n"
                        "2. O que faltou ou poderia derrubá-lo numa pegadinha de prova.\n"
                        "3. Uma frase-chave curta para memorização."
                    )
                    with st.spinner("Corrigindo sua resposta..."):
                        try:
                            feedback = chamar_gemini(
                                prompt_feedback, temperatura=0.3
                            )
                            st.session_state["retorno_aluno"] = feedback
                        except Exception as err:
                            st.error(str(err))

        if st.session_state["retorno_aluno"]:
            with st.container(border=True):
                st.markdown("### ✅ Correção e Retorno do Professor")
                st.markdown(st.session_state["retorno_aluno"])


# ==============================================================================
# ABA 2: SIMULADOS (SEM OPÇÃO EM BRANCO + AULA PÓS-SIMULADO + PDF + ANKI)
# ==============================================================================
with aba_simulado:
    st.subheader("Simulado Direcionado (Resposta Obrigatória + Aula Pós-Prova + PDF + Anki)")
    st.info(
        "Neste simulado **não existe opção de deixar em branco**: todas as questões exigem marcação para treinar tomada de decisão. "
        "As questões são elaboradas com base no **concurso informado** e no padrão das **últimas 2 provas** desse concurso."
    )

    with st.container(border=True):
        c1, c2 = st.columns([1.2, 1.5])
        with c1:
            concurso_alvo = st.text_input(
                "Concurso / Prova de Referência",
                placeholder="Ex.: PMAL 2021, PMPE 2024...",
                help="Informe o concurso e/ou ano de referência (ex.: PMAL 2021). O simulado usará essa referência e o padrão das últimas 2 provas do concurso.",
            )
        with c2:
            topico_sim = st.text_input(
                "Disciplina / Assunto",
                placeholder="Ex.: Direito Constitucional, Português, Direito Administrativo...",
            )

        c3, c4, c5 = st.columns([1, 1, 1])
        with c3:
            limite_personalizado = st.number_input(
                "Limite máx. (questões)",
                min_value=1,
                max_value=200,
                value=LIMITE_MAX_QUESTOES,
                step=5,
                help="Define até quantas questões você pode pedir neste simulado.",
            )
        with c4:
            qtd_questoes = st.number_input(
                "Quantidade de questões",
                min_value=1,
                max_value=int(limite_personalizado),
                value=min(5, int(limite_personalizado)),
                step=1,
            )
        with c5:
            tem_pdf = bool(st.session_state["pdf_texto"])
            usar_pdf_sim = st.checkbox(
                "Usar PDF carregado",
                value=tem_pdf,
                disabled=not tem_pdf,
            )

        if st.button("Gerar Novo Simulado", type="primary", use_container_width=True):
            if (
                not concurso_alvo.strip()
                and not topico_sim.strip()
                and not (usar_pdf_sim and tem_pdf)
            ):
                st.error(
                    "Informe o concurso, a disciplina/assunto ou marque o uso do PDF carregado."
                )
            else:
                eh_cebraspe = "Cebraspe" in banca_ativa
                if eh_cebraspe:
                    formato_instrucao = (
                        'Cada questão deve ser no estilo Cebraspe (afirmação para julgar como "Certo" ou "Errado"), '
                        'com "alternativas": ["Certo", "Errado"] e "gabarito" exatamente "Certo" ou "Errado".'
                    )
                else:
                    formato_instrucao = (
                        'Cada questão deve ser no estilo AOCP (múltipla escolha com 5 alternativas), '
                        'com "alternativas": ["A) ...", "B) ...", "C) ...", "D) ...", "E) ..."] e "gabarito" igual ao texto exato da alternativa correta.'
                    )

                base_pdf = ""
                if usar_pdf_sim and tem_pdf:
                    base_pdf = (
                        "\nBaseie-se prioritariamente neste conteúdo do PDF:\n"
                        f"{st.session_state['pdf_texto'][:14000]}"
                    )

                concurso_ref = concurso_alvo.strip() or banca_ativa
                disciplina_alvo = (
                    topico_sim.strip()
                    or ("Conteúdo do PDF enviado" if usar_pdf_sim and tem_pdf else "Conteúdo geral do edital")
                )
                rotulo_topico = (
                    f"{concurso_alvo.strip()} — {topico_sim.strip()}"
                    if concurso_alvo.strip() and topico_sim.strip()
                    else (concurso_alvo.strip() or disciplina_alvo)
                )

                prompt_sim = (
                    f"Crie um simulado com exatamente {int(qtd_questoes)} questões inéditas.\n"
                    f"Concurso/Prova de referência especificada pelo aluno: {concurso_ref}.\n"
                    f"Banca/Formato base: {banca_ativa}.\n"
                    f"Disciplina/Assunto: {disciplina_alvo}.\n"
                    f"Diretriz obrigatória: baseie o estilo de cobrança, o nível de dificuldade, as pegadinhas e os temas recorrentes "
                    f"na prova/referência indicada ({concurso_ref}) e no padrão das últimas 2 provas realizadas desse concurso, "
                    f"sem copiar literalmente enunciados protegidos por direitos autorais; crie questões inéditas fiéis a esse padrão.\n"
                    f"{formato_instrucao}\n"
                    f"{base_pdf}\n\n"
                    "Retorne APENAS um JSON válido no seguinte formato (uma lista de objetos):\n"
                    "[\n"
                    "  {\n"
                    '    "numero": 1,\n'
                    '    "enunciado": "Texto completo da questão...",\n'
                    '    "alternativas": ["Certo", "Errado"],\n'
                    '    "gabarito": "Errado",\n'
                    '    "explicacao": "Fundamento legal/doutrinário curto e direto mostrando o erro ou acerto e como isso aparece nas provas do concurso."\n'
                    "  }\n"
                    "]"
                )
                with st.spinner(
                    f"Montando questões com base em {concurso_ref} e nas últimas 2 provas..."
                ):
                    try:
                        raw = chamar_gemini(
                            prompt_sim, temperatura=0.45, json_mode=True
                        )
                        questoes = json.loads(raw)
                        if not isinstance(questoes, list) or len(questoes) == 0:
                            raise ValueError(
                                "Formato de questões inválido retornado pela IA."
                            )

                        st.session_state["simulado_questoes"] = questoes
                        st.session_state["simulado_corrigido"] = False
                        st.session_state["simulado_banca"] = (
                            f"{banca_ativa} | Ref: {concurso_ref}"
                        )
                        st.session_state["simulado_topico"] = rotulo_topico
                        st.session_state["aula_pos_simulado"] = ""
                        for idx in range(len(questoes)):
                            st.session_state.pop(f"resp_q_{idx}", None)
                        st.rerun()
                    except Exception as err:
                        st.error(f"Erro ao gerar simulado: {err}")

    questoes = st.session_state["simulado_questoes"]
    if questoes:
        st.divider()
        respondidas = 0

        for idx, q in enumerate(questoes):
            with st.container(border=True):
                st.markdown(f"**Questão {q.get('numero', idx + 1)}**")
                st.write(q["enunciado"])

                escolha = st.radio(
                    "Marque sua resposta (obrigatório):",
                    options=q["alternativas"],
                    index=None,
                    key=f"resp_q_{idx}",
                    disabled=st.session_state["simulado_corrigido"],
                )
                if escolha is not None:
                    respondidas += 1

        st.caption(
            f"Progresso: **{respondidas} de {len(questoes)}** questões respondidas."
        )

        if not st.session_state["simulado_corrigido"]:
            if st.button(
                "Finalizar e Corrigir Simulado",
                type="primary",
                use_container_width=True,
            ):
                if respondidas < len(questoes):
                    faltam = len(questoes) - respondidas
                    st.error(
                        f"Você ainda não respondeu {faltam} questão(ões). "
                        "Como a opção em branco foi removida, marque todas antes de finalizar."
                    )
                else:
                    st.session_state["simulado_corrigido"] = True
                    st.session_state["aula_pos_simulado"] = ""
                    st.rerun()

        if st.session_state["simulado_corrigido"]:
            acertos = 0
            erros = []

            for idx, q in enumerate(questoes):
                resp_aluno = st.session_state.get(f"resp_q_{idx}")
                gabarito = q["gabarito"]
                if resp_aluno == gabarito:
                    acertos += 1
                else:
                    erros.append(
                        {
                            "numero": q.get("numero", idx + 1),
                            "enunciado": q["enunciado"],
                            "sua_resposta": resp_aluno,
                            "gabarito": gabarito,
                            "explicacao": q["explicacao"],
                        }
                    )

            total = len(questoes)
            taxa = (acertos / total) * 100

            st.subheader("📊 Resultado do Simulado")
            m1, m2, m3 = st.columns(3)
            m1.metric("Acertos", f"{acertos}/{total}")
            m2.metric("Erros", len(erros))
            m3.metric("Aproveitamento", f"{taxa:.1f}%")

            for idx, q in enumerate(questoes):
                resp_aluno = st.session_state.get(f"resp_q_{idx}")
                gabarito = q["gabarito"]
                acertou = resp_aluno == gabarito

                with st.container(border=True):
                    if acertou:
                        st.success(
                            f"✅ Questão {q.get('numero', idx + 1)} — Você acertou ({resp_aluno})"
                        )
                    else:
                        st.error(
                            f"❌ Questão {q.get('numero', idx + 1)} — Você marcou: **{resp_aluno}** | Gabarito: **{gabarito}**"
                        )
                    st.write(q["enunciado"])
                    st.markdown(f"**Fundamento:** {q['explicacao']}")

            # ==================================================================
            # AULA DE CORREÇÃO E APROFUNDAMENTO PÓS-SIMULADO + DOWNLOAD EM PDF
            # ==================================================================
            st.divider()
            st.subheader("🎓 Aula do Professor: Por que você errou e como dominar")

            if not erros:
                st.success(
                    "Excelente desempenho: você não cometeu erros neste simulado! "
                    "Mesmo assim, pode pedir uma aula de consolidação de alto nível se quiser."
                )

            if st.button(
                "Gerar Aula Completa Explicando os Erros (com Rigor e Didática)",
                type="primary",
                use_container_width=True,
                key="btn_aula_pos_simulado",
            ):
                resumo_erros = "\n\n".join(
                    [
                        f"Questão {e['numero']}:\n"
                        f"Enunciado: {e['enunciado']}\n"
                        f"Marcação do aluno: {e['sua_resposta']}\n"
                        f"Gabarito oficial: {e['gabarito']}\n"
                        f"Fundamento base: {e['explicacao']}"
                        for e in erros
                    ]
                )
                prompt_aula_pos = (
                    "Você é um professor de elite para concursos policiais, reconhecido pelo rigor técnico, "
                    "clareza didática e capacidade de fazer o aluno entender de verdade para nunca mais errar.\n"
                    f"Contexto do simulado: {st.session_state['simulado_banca']} | Tópico: {st.session_state['simulado_topico']} | "
                    f"Aproveitamento: {taxa:.1f}% ({acertos}/{total}).\n\n"
                    f"Questões erradas pelo aluno:\n{resumo_erros if erros else 'Nenhuma questão errada; faça uma aula avançada de consolidação e pegadinhas recorrentes.'}\n\n"
                    "Ministre uma AULA COMPLETA, RIGOROSA E DIDÁTICA em português do Brasil estruturada exatamente assim:\n"
                    "1. **Diagnóstico Geral do Desempenho**: avalie com franqueza e rigor o que o resultado mostra sobre o domínio do assunto e o nível de atenção à prova.\n"
                    "2. **Anatomia de Cada Erro (Por que errou e qual foi a armadilha)**: para cada questão errada, explique:\n"
                    "   - Onde o raciocínio tropeçou ou qual palavra/conceito induziu ao erro;\n"
                    "   - A regra completa e rigorosa (lei, instituto, norma ou princípio aplicável, incluindo exceções);\n"
                    "   - Como a banca costuma cobrar isso nas provas de referência para derrubar candidatos.\n"
                    "3. **Aula Magistral de Consolidação**: conecte os pontos críticos em uma explicação coesa e profunda para o aluno realmente aprender a lógica por trás do tema.\n"
                    "4. **Regra de Ouro / Checklist Anti-Erro**: pontos curtos e objetivos para levar para a hora da prova."
                )
                with st.spinner("Preparando aula rigorosa sobre seus erros..."):
                    try:
                        aula_texto = chamar_gemini(prompt_aula_pos, temperatura=0.35)
                        st.session_state["aula_pos_simulado"] = aula_texto
                        st.rerun()
                    except Exception as err:
                        st.error(f"Erro ao gerar aula pós-simulado: {err}")

            if st.session_state["aula_pos_simulado"]:
                with st.container(border=True):
                    st.markdown(st.session_state["aula_pos_simulado"])
                    pdf_pos_simulado = gerar_pdf_aula(
                        titulo="Aula Pos-Simulado - Correcao e Aprofundamento",
                        subtitulo=(
                            f"{st.session_state['simulado_banca']} | "
                            f"{st.session_state['simulado_topico']} | "
                            f"Aproveitamento: {taxa:.1f}%"
                        ),
                        conteudo_md=st.session_state["aula_pos_simulado"],
                    )
                    st.download_button(
                        label="📄 Baixar Aula Pós-Simulado em PDF",
                        data=pdf_pos_simulado,
                        file_name=f"aula_pos_simulado_{datetime.now().strftime('%Y%m%d_%H%M')}.pdf",
                        mime="application/pdf",
                        use_container_width=True,
                        key="btn_pdf_pos_simulado",
                    )

            st.divider()
            st.subheader(
                "🃏 Código / Importação Rápida para o Anki (Erros do Simulado)"
            )

            if not erros:
                st.success(
                    "Parabéns! Você gabaritou o simulado — nenhum erro para enviar ao Anki."
                )
            else:
                if st.button(
                    "Salvar todos os erros na Revisão Espaçada do App",
                    use_container_width=True,
                ):
                    for err in erros:
                        salvar_revisao(
                            banca=st.session_state["simulado_banca"],
                            topico=st.session_state["simulado_topico"],
                            pergunta=err["enunciado"],
                            resposta_correta=err["gabarito"],
                            explicacao=err["explicacao"],
                        )
                    st.success(
                        f"{len(erros)} questão(ões) errada(s) salva(s) na aba Revisão Espaçada!"
                    )

                linhas_anki_csv = []
                blocos_anki_texto = []

                for err in erros:
                    frente = (
                        f"[{st.session_state['simulado_banca']} - {st.session_state['simulado_topico']}] "
                        f"{err['enunciado']} (Você marcou: {err['sua_resposta']})"
                    ).replace("\n", " ").replace(";", ",")

                    verso = (
                        f"Gabarito: {err['gabarito']} | Fundamento: {err['explicacao']}"
                    ).replace("\n", " ").replace(";", ",")

                    linhas_anki_csv.append(f"{frente};{verso}")
                    blocos_anki_texto.append(
                        f"FRENTE:\n{err['enunciado']}\n(Seu erro: {err['sua_resposta']})\n\n"
                        f"VERSO:\nGabarito: {err['gabarito']}\nFundamento: {err['explicacao']}\n"
                        + "-" * 50
                    )

                conteudo_csv_anki = "\n".join(linhas_anki_csv)
                conteudo_visual_anki = "\n".join(blocos_anki_texto)
                nome_arq_anki = f"anki_erros_{datetime.now().strftime('%Y%m%d_%H%M')}.txt"

                st.markdown(
                    "**1. Código pronto para importar no Anki (`Frente;Verso` — separador ponto e vírgula `;`):**"
                )
                st.code(conteudo_csv_anki, language="text")

                st.download_button(
                    label="⬇️ Baixar arquivo .TXT pronto para importar no Anki",
                    data=conteudo_csv_anki.encode("utf-8"),
                    file_name=nome_arq_anki,
                    mime="text/plain",
                    use_container_width=True,
                )

                with st.expander("Visualizar cards em formato Frente / Verso legível"):
                    st.code(conteudo_visual_anki, language="text")


# ==============================================================================
# ABA 3: REVISÃO ESPAÇADA (SRS)
# ==============================================================================
with aba_revisao:
    st.subheader("🔁 Revisão Espaçada dos Erros")
    pendentes = listar_revisoes_pendentes()

    if not pendentes:
        st.success(
            "Nenhuma revisão pendente para hoje! Faça um simulado e salve seus erros para revisar aqui."
        )
    else:
        (
            rev_id,
            banca_r,
            topico_r,
            pergunta_r,
            gabarito_r,
            explicacao_r,
            intervalo_r,
            prox_r,
        ) = pendentes[0]
        st.caption(
            f"Fila de hoje: **{len(pendentes)} card(s) pendente(s)** | Intervalo atual: {intervalo_r} dia(s)"
        )

        with st.container(border=True):
            st.markdown(f"**Banca:** {banca_r} | **Tópico:** {topico_r}")
            st.markdown("### Pergunta / Afirmação")
            st.write(pergunta_r)

            if st.checkbox("Mostrar gabarito e explicação", key=f"ver_rev_{rev_id}"):
                st.success(f"**Gabarito:** {gabarito_r}")
                st.info(f"**Explicação:** {explicacao_r}")

                st.markdown("**Como foi sua lembrança?**")
                b1, b2, b3 = st.columns(3)
                if b1.button("Errei / Difícil (1 dia)", use_container_width=True):
                    atualizar_revisao(rev_id, 1)
                    st.rerun()
                if b2.button(
                    "Acertei com esforço (+3 dias)", use_container_width=True
                ):
                    atualizar_revisao(rev_id, max(3, intervalo_r + 2))
                    st.rerun()
                if b3.button(
                    "Fácil (Dobrar intervalo)", use_container_width=True
                ):
                    atualizar_revisao(rev_id, max(4, intervalo_r * 2))
                    st.rerun()
