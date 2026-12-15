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

try:
    from fpdf import FPDF  # type: ignore
    TEM_FPDF = True
except Exception:
    FPDF = None
    TEM_FPDF = False

# ==============================================================================
# CONFIGURAÇÃO DA API KEY (SOMENTE NO CÓDIGO / AMBIENTE — NÃO APARECE NA TELA)
# Se for rodar localmente sem variáveis de ambiente, cole sua chave abaixo:
CHAVE_API_LOCAL = ""
# ==============================================================================

st.set_page_config(
    page_title="Professor IA — Estudos para Concursos",
    page_icon="🎓",
    layout="wide",
    initial_sidebar_state="expanded",
)

DB_PATH = "/tmp/memoria_estudos.db"
MODELOS_FALLBACK = [
    "gemini-3.8-flash",
    "gemini-3.5-flash-lite",
    "gemini-2.5-flash",
]
LIMITE_MAX_QUESTOES = 50


# ==============================================================================
# ESTILO VISUAL
# ==============================================================================
def aplicar_estilo():
    st.markdown(
        """
        <style>
            @import url('https://fonts.googleapis.com/css2?family=Plus+Jakarta+Sans:wght@400;500;600;700;800&display=swap');

            html, body, [class*="css"] {
                font-family: 'Plus Jakarta Sans', -apple-system, BlinkMacSystemFont, sans-serif;
            }

            .stApp {
                background:
                    radial-gradient(circle at 10% 8%, rgba(59, 130, 246, 0.15), transparent 38%),
                    radial-gradient(circle at 90% 10%, rgba(16, 185, 129, 0.09), transparent 35%),
                    #0B1120;
            }

            .block-container {
                padding-top: 1.5rem;
                padding-bottom: 3rem;
                max-width: 1240px;
            }

            .prof-hero {
                background: linear-gradient(135deg, rgba(30, 41, 59, 0.95) 0%, rgba(15, 23, 42, 0.98) 65%, rgba(23, 37, 84, 0.82) 100%);
                border: 1px solid rgba(148, 163, 184, 0.24);
                border-radius: 18px;
                padding: 1.45rem 1.65rem;
                margin-bottom: 1.2rem;
                box-shadow: 0 14px 34px -12px rgba(2, 6, 23, 0.78);
            }

            .prof-hero-titulo {
                font-size: 1.62rem;
                font-weight: 800;
                letter-spacing: -0.02em;
                color: #F8FAFC;
                margin: 0;
            }

            .prof-hero-sub {
                font-size: 0.94rem;
                color: #CBD5E1;
                margin: 0.35rem 0 0 0;
                line-height: 1.5;
            }

            .prof-pill {
                display: inline-flex;
                align-items: center;
                gap: 0.4rem;
                background: rgba(59, 130, 246, 0.22);
                border: 1px solid rgba(96, 165, 250, 0.44);
                color: #E0F2FE;
                font-size: 0.8rem;
                font-weight: 700;
                padding: 0.32rem 0.78rem;
                border-radius: 999px;
                margin-top: 0.75rem;
            }

            .secao-rotulo {
                font-size: 0.74rem;
                font-weight: 800;
                text-transform: uppercase;
                letter-spacing: 0.08em;
                color: #60A5FA;
                margin-bottom: 0.2rem;
            }

            div[data-testid="stVerticalBlockBorderWrapper"] {
                background: rgba(15, 23, 42, 0.75);
                border: 1px solid rgba(148, 163, 184, 0.16);
                border-radius: 16px;
                padding: 0.35rem 0.55rem;
                box-shadow: 0 8px 24px -12px rgba(2, 6, 23, 0.65);
            }

            div[data-testid="stMetric"] {
                background: linear-gradient(145deg, rgba(30, 41, 59, 0.78), rgba(15, 23, 42, 0.90));
                border: 1px solid rgba(148, 163, 184, 0.2);
                border-radius: 14px;
                padding: 0.85rem 1rem;
            }

            .stTabs [data-baseweb="tab-list"] {
                gap: 0.45rem;
                background: rgba(15, 23, 42, 0.68);
                padding: 0.35rem;
                border-radius: 14px;
                border: 1px solid rgba(148, 163, 184, 0.14);
                margin-bottom: 0.85rem;
            }

            .stTabs [data-baseweb="tab"] {
                border-radius: 10px;
                padding: 0.55rem 0.95rem;
                font-weight: 700;
                color: #94A3B8;
            }

            .stTabs [aria-selected="true"] {
                background: rgba(59, 130, 246, 0.24) !important;
                color: #F8FAFC !important;
                border: 1px solid rgba(96, 165, 250, 0.45) !important;
            }

            .stButton > button, .stDownloadButton > button {
                border-radius: 11px;
                font-weight: 700;
                padding: 0.55rem 1rem;
            }

            section[data-testid="stSidebar"] {
                background: linear-gradient(180deg, #0F172A 0%, #090E1A 100%);
                border-right: 1px solid rgba(148, 163, 184, 0.14);
            }
        </style>
        """,
        unsafe_allow_html=True,
    )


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


def chamar_gemini(
    prompt: str,
    temperatura: float = 0.4,
    json_mode: bool = False,
    max_tokens: int = 8192,
) -> str:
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
        max_output_tokens=max_tokens,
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
        "📖": "",
    }
    for k, v in substituicoes.items():
        texto = texto.replace(k, v)
    texto = re.sub(r"\*\*|\*|#|`", "", texto)
    normalizado = unicodedata.normalize("NFKD", texto)
    sem_acentos = "".join(c for c in normalizado if not unicodedata.combining(c))
    return sem_acentos.encode("latin-1", errors="ignore").decode("latin-1")


def _escapar_pdf(texto: str) -> str:
    return texto.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")


def _gerar_pdf_fpdf(titulo: str, subtitulo: str, conteudo_md: str) -> bytes:
    pdf = FPDF(orientation="P", unit="mm", format="A4")
    pdf.set_auto_page_break(auto=True, margin=16)
    pdf.add_page()

    pdf.set_font("Helvetica", "B", 16)
    pdf.set_text_color(20, 30, 55)
    pdf.multi_cell(0, 8, _texto_latin1_seguro(titulo))

    pdf.set_font("Helvetica", "I", 10)
    pdf.set_text_color(80, 95, 120)
    pdf.multi_cell(0, 6, _texto_latin1_seguro(subtitulo))

    pdf.set_font("Helvetica", "", 9)
    pdf.set_text_color(110, 120, 135)
    pdf.cell(0, 6, f"Gerado em: {datetime.now().strftime('%d/%m/%Y %H:%M')}", ln=True)
    pdf.ln(3)

    pdf.set_text_color(25, 28, 34)
    for raw_line in conteudo_md.splitlines():
        stripped = raw_line.strip()
        if stripped == "---NOVA_PAGINA---":
            pdf.add_page()
            continue
        if not stripped:
            pdf.ln(2.5)
            continue

        if stripped.startswith("## "):
            pdf.ln(3)
            pdf.set_font("Helvetica", "B", 13)
            pdf.set_text_color(25, 55, 115)
            pdf.multi_cell(0, 7, _texto_latin1_seguro(stripped[3:]))
            pdf.set_text_color(25, 28, 34)
            pdf.ln(1)
        elif stripped.startswith("### "):
            pdf.ln(2)
            pdf.set_font("Helvetica", "B", 11)
            pdf.set_text_color(35, 75, 145)
            pdf.multi_cell(0, 6.5, _texto_latin1_seguro(stripped[4:]))
            pdf.set_text_color(25, 28, 34)
        else:
            pdf.set_font("Helvetica", "", 10.5)
            limpo = _texto_latin1_seguro(stripped)
            for token in limpo.split():
                if len(token) > 75:
                    limpo = limpo.replace(token, token[:75])
            pdf.multi_cell(0, 5.8, limpo)

    saida = pdf.output(dest="S")
    if isinstance(saida, bytearray):
        return bytes(saida)
    if isinstance(saida, str):
        return saida.encode("latin-1", errors="replace")
    return bytes(saida)


def gerar_pdf_aula(titulo: str, subtitulo: str, conteudo_md: str) -> bytes:
    if TEM_FPDF and FPDF is not None:
        try:
            return _gerar_pdf_fpdf(titulo, subtitulo, conteudo_md)
        except Exception:
            pass

    linhas_pdf = []
    cabecalho = [
        _texto_latin1_seguro(titulo)[:85],
        _texto_latin1_seguro(subtitulo)[:105],
        f"Gerado em: {datetime.now().strftime('%d/%m/%Y %H:%M')}",
        "-" * 88,
    ]
    linhas_pdf.extend(cabecalho)
    linhas_por_pagina = 46

    for paragrafo in conteudo_md.splitlines():
        raw_p = paragrafo.strip()
        if raw_p == "---NOVA_PAGINA---":
            faltam = linhas_por_pagina - (len(linhas_pdf) % linhas_por_pagina)
            if faltam < linhas_por_pagina:
                linhas_pdf.extend([""] * faltam)
            continue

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


def dividir_topicos_edital(texto_edital: str, itens_por_bloco: int = 2) -> list[str]:
    linhas = [
        re.sub(r"^[\-\*\d\.\)\s]+", "", ln).strip()
        for ln in texto_edital.splitlines()
        if ln.strip()
    ]
    linhas = [ln for ln in linhas if len(ln) > 2]
    if not linhas:
        return [texto_edital.strip()]
    blocos = []
    for i in range(0, len(linhas), itens_por_bloco):
        blocos.append("\n".join(f"- {item}" for item in linhas[i : i + itens_por_bloco]))
    return blocos


# ==============================================================================
# 2. ESTADO INICIAL DA SESSÃO
# ==============================================================================
aplicar_estilo()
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
    "ebook_conteudo": "",
    "ebook_titulo": "",
}
for k, v in defaults.items():
    if k not in st.session_state:
        st.session_state[k] = v


# ==============================================================================
# 3. BARRA LATERAL
# ==============================================================================
with st.sidebar:
    st.markdown('<div class="secao-rotulo">Configuração</div>', unsafe_allow_html=True)
    st.title("🎓 Painel de Estudos")

    banca_ativa = st.selectbox(
        "Foco / Banca do Concurso",
        [
            "PMAL (Cebraspe — Certo/Errado)",
            "PMPE (Instituto AOCP — Múltipla Escolha)",
        ],
    )

    st.divider()
    st.markdown('<div class="secao-rotulo">Material de Apoio</div>', unsafe_allow_html=True)
    st.subheader("📄 Apostila ou Lei em PDF")
    arquivo_pdf = st.file_uploader("Enviar arquivo PDF", type=["pdf"])

    if arquivo_pdf is not None and arquivo_pdf.name != st.session_state["pdf_nome"]:
        with st.spinner("Lendo páginas do PDF..."):
            texto_extraido = extrair_texto_pdf(arquivo_pdf)
            st.session_state["pdf_nome"] = arquivo_pdf.name
            st.session_state["pdf_texto"] = texto_extraido

    if st.session_state["pdf_nome"]:
        st.success(f"Ativo: {st.session_state['pdf_nome']}")
        if st.button("Remover PDF carregado", use_container_width=True):
            st.session_state["pdf_nome"] = None
            st.session_state["pdf_texto"] = ""
            st.rerun()
    else:
        st.caption("Nenhum PDF carregado no momento.")

    st.divider()
    st.markdown('<div class="secao-rotulo">Memória e Revisão</div>', unsafe_allow_html=True)
    pendentes_total = len(listar_revisoes_pendentes())
    st.metric("Revisões pendentes hoje", pendentes_total)


# ==============================================================================
# 4. CABEÇALHO E ABAS PRINCIPAIS
# ==============================================================================
st.markdown(
    f"""
    <div class="prof-hero">
        <h1 class="prof-hero-titulo">Professor IA — Estudos para Concursos</h1>
        <p class="prof-hero-sub">Estudo ativo, simulados direcionados, aula pós-prova, e-book completo do edital verticalizado e revisão espaçada.</p>
        <div class="prof-pill">🎯 Foco ativo: {banca_ativa}</div>
    </div>
    """,
    unsafe_allow_html=True,
)

if not obter_api_key():
    st.warning(
        "⚠️ Chave de API não detectada. Para ativar a IA, configure GEMINI_API_KEY "
        "em .streamlit/secrets.toml, nas variáveis de ambiente ou na constante CHAVE_API_LOCAL no topo do app_web.py."
    )

aba_estudos, aba_simulado, aba_ebook, aba_revisao = st.tabs(
    [
        "🧠 IA Focada em Estudos",
        "📝 Simulados + Aula + Anki",
        "📖 E-book do Edital",
        "🔁 Revisão Espaçada",
    ]
)


# ==============================================================================
# ABA 1: IA FOCADA EM ESTUDOS
# ==============================================================================
with aba_estudos:
    st.markdown('<div class="secao-rotulo">Estudo Guiado</div>', unsafe_allow_html=True)
    st.subheader("Estudo Ativo e Aprofundado com IA")

    with st.container(border=True):
        col1, col2 = st.columns([2, 1])
        with col1:
            tema_estudo = st.text_input(
                "Assunto ou dúvida para estudar agora",
                placeholder="Ex.: Atos Administrativos (requisitos e atributos), Crase, Direitos Humanos...",
            )
        with col2:
            modo_aula = st.selectbox(
                "Abordagem da aula",
                [
                    "Aula completa + Pegadinhas de banca",
                    "Esquema visual / Mapa mental em texto",
                    "Destrinchar exceções e casos difíceis",
                    "Explicar trecho do PDF carregado",
                ],
            )

        col_btn1, col_btn2 = st.columns([2, 1])
        gerar_aula = col_btn1.button(
            "Estudar agora com IA", type="primary", use_container_width=True
        )
        limpar_aula = col_btn2.button("Limpar tela", use_container_width=True)

        if limpar_aula:
            st.session_state["aula_resposta"] = ""
            st.session_state["aula_pergunta_anterior"] = ""
            st.session_state["retorno_aluno"] = ""
            st.rerun()

        if gerar_aula:
            if not tema_estudo.strip() and not st.session_state["pdf_texto"]:
                st.error("Digite um tema ou carregue um PDF na barra lateral.")
            else:
                contexto_pdf = (
                    f"\n\nMATERIAL DO PDF DO ALUNO (trecho):\n{st.session_state['pdf_texto'][:14000]}"
                    if st.session_state["pdf_texto"]
                    else ""
                )
                prompt_aula = (
                    f"Você é um professor especialista em concursos, focado em {banca_ativa}.\n"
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
            st.markdown("### ✍️ Checagem Ativa")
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
                            feedback = chamar_gemini(prompt_feedback, temperatura=0.3)
                            st.session_state["retorno_aluno"] = feedback
                        except Exception as err:
                            st.error(str(err))

        if st.session_state["retorno_aluno"]:
            with st.container(border=True):
                st.markdown("### ✅ Correção e Retorno do Professor")
                st.markdown(st.session_state["retorno_aluno"])


# ==============================================================================
# ABA 2: SIMULADOS
# ==============================================================================
with aba_simulado:
    st.markdown('<div class="secao-rotulo">Treino de Prova</div>', unsafe_allow_html=True)
    st.subheader("Simulado Direcionado (Resposta Obrigatória + Aula Pós-Prova + Anki)")
    st.caption(
        "Sem opção em branco. Questões geradas com base no concurso informado e no padrão das últimas 2 provas desse concurso."
    )

    with st.container(border=True):
        c1, c2 = st.columns([1.2, 1.5])
        with c1:
            concurso_alvo = st.text_input(
                "Concurso / Prova de Referência",
                placeholder="Ex.: PMAL 2021, PMPE 2024...",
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

                base_pdf = (
                    f"\nBaseie-se prioritariamente neste conteúdo do PDF:\n{st.session_state['pdf_texto'][:14000]}"
                    if usar_pdf_sim and tem_pdf
                    else ""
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
                            prompt_sim, temperatura=0.45, json_mode=True, max_tokens=8192
                        )
                        questoes = json.loads(raw)
                        if not isinstance(questoes, list) or len(questoes) == 0:
                            raise ValueError("Formato de questões inválido retornado pela IA.")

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
                    "Você é um professor de elite para concursos, reconhecido pelo rigor técnico, "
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
                        aula_texto = chamar_gemini(
                            prompt_aula_pos, temperatura=0.35, max_tokens=8192
                        )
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
                    "**Código pronto para importar no Anki (`Frente;Verso` — separador ponto e vírgula `;`):**"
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
# ABA 3: E-BOOK DE RESUMÃO COMPLETO (GERAÇÃO POR CAPÍTULOS SEM RESUMIR)
# ==============================================================================
with aba_ebook:
    st.markdown('<div class="secao-rotulo">Material de Estudo Completo</div>', unsafe_allow_html=True)
    st.subheader("📖 E-book de Resumão para Estudos (Edital Verticalizado)")
    st.caption(
        "Monta um e-book longo e didático, capítulo por capítulo, sem resumir por cima — pronto para estudar e baixar em PDF."
    )

    with st.container(border=True):
        eb1, eb2, eb3 = st.columns([1.4, 1, 0.9])
        with eb1:
            titulo_ebook = st.text_input(
                "Título do E-book / Disciplina",
                placeholder="Ex.: Direito Administrativo — Resumão Completo",
            )
        with eb2:
            nivel_detalhe = st.selectbox(
                "Profundidade das aulas",
                [
                    "Aula completa e didática (do zero à prova)",
                    "Resumão denso com lei seca, exceções e pegadinhas",
                    "Aprofundado com exemplos práticos e casos de prova",
                ],
            )
        with eb3:
            itens_por_capitulo = st.number_input(
                "Tópicos por bloco",
                min_value=1,
                max_value=5,
                value=2,
                step=1,
                help="Menor número = capítulos mais longos e detalhados, com mais páginas no PDF.",
            )

        edital_verticalizado_txt = st.text_area(
            "Cole os tópicos do edital verticalizado (um por linha ou bloco)",
            height=220,
            placeholder=(
                "Cole aqui os tópicos do edital verticalizado...\n"
                "Ex.:\n"
                "1. Administração Pública: conceitos, princípios expressos e implícitos\n"
                "2. Poderes administrativos: vinculado, discricionário, hierárquico, disciplinar, regulamentar e de polícia\n"
                "3. Atos administrativos: requisitos, atributos, extinção e convalidação\n"
                "4. Responsabilidade civil do Estado: teoria objetiva, excludentes e ação regressiva"
            ),
        )

        usar_pdf_ebook = st.checkbox(
            "Incluir também o texto do PDF carregado na barra lateral como apoio",
            value=bool(st.session_state["pdf_texto"]),
            disabled=not bool(st.session_state["pdf_texto"]),
        )

        b_eb1, b_eb2 = st.columns([2, 1])
        gerar_ebook = b_eb1.button(
            "Gerar E-book Completo em Aulas",
            type="primary",
            use_container_width=True,
        )
        limpar_ebook = b_eb2.button("Limpar E-book", use_container_width=True)

        if limpar_ebook:
            st.session_state["ebook_conteudo"] = ""
            st.session_state["ebook_titulo"] = ""
            st.rerun()

        if gerar_ebook:
            texto_pdf_apoio = (
                f"\n\nMATERIAL COMPLEMENTAR DO PDF:\n{st.session_state['pdf_texto'][:12000]}"
                if usar_pdf_ebook and st.session_state["pdf_texto"]
                else ""
            )
            conteudo_base = edital_verticalizado_txt.strip()
            if not conteudo_base and not texto_pdf_apoio:
                st.error(
                    "Cole os tópicos do edital verticalizado ou marque o uso de um PDF carregado."
                )
            else:
                titulo_final = (
                    titulo_ebook.strip()
                    or "E-book de Resumão — Edital Verticalizado"
                )
                if conteudo_base:
                    blocos_topicos = dividir_topicos_edital(
                        conteudo_base, itens_por_bloco=int(itens_por_capitulo)
                    )
                else:
                    blocos_topicos = ["Extrair e desenvolver os tópicos centrais do PDF de apoio."]

                partes_ebook = [
                    f"# {titulo_final}\n"
                    f"**Banca / Foco:** {banca_ativa}  \n"
                    f"**Estilo:** {nivel_detalhe}  \n"
                    f"**Total de capítulos:** {len(blocos_topicos)}\n\n"
                    "## Sumário dos Capítulos\n"
                    + "\n".join(
                        f"- **Capítulo {idx}:** {bloco.splitlines()[0].lstrip('- ').strip()}"
                        for idx, bloco in enumerate(blocos_topicos, start=1)
                    )
                ]

                barra_progresso = st.progress(0)
                status_txt = st.empty()

                try:
                    for idx, bloco in enumerate(blocos_topicos, start=1):
                        status_txt.info(
                            f"Escrevendo Capítulo {idx} de {len(blocos_topicos)} com aula aprofundada..."
                        )
                        prompt_cap = (
                            "Você é um professor excelente, didático e rigoroso de concursos. "
                            "Escreva um capítulo longo, claro e bem estruturado de um E-BOOK DE RESUMÃO PARA ESTUDOS. "
                            "NÃO resuma por cima e NÃO faça tópicos vagos: ensine de verdade para o aluno entender tudo.\n\n"
                            f"Título geral do e-book: {titulo_final}\n"
                            f"Banca/Foco: {banca_ativa}\n"
                            f"Estilo: {nivel_detalhe}\n"
                            f"Capítulo atual: Capítulo {idx} de {len(blocos_topicos)}\n\n"
                            f"Tópicos deste capítulo:\n{bloco}\n"
                            f"{texto_pdf_apoio}\n\n"
                            "Para CADA tópico deste capítulo, escreva seções completas com:\n"
                            "### Aula Explicativa (Do Zero à Compreensão Real)\n"
                            "Explique o conceito central, a lógica por trás da regra e como ela funciona na prática, em linguagem clara e envolvente.\n"
                            "### Pontos Essenciais, Regras e Exceções de Prova\n"
                            "Detalhe os requisitos, classificações, prazos ou hipóteses que caem, destacando o que muda a regra.\n"
                            "### Pegadinhas Clássicas da Banca\n"
                            "Mostre como a banca costuma inverter conceitos, misturar institutos ou criar armadilhas.\n"
                            "### Resumo de Fixação do Tópico\n"
                            "Feche o tópico com os pontos-chave essenciais para revisão rápida."
                        )
                        cap_texto = chamar_gemini(
                            prompt_cap, temperatura=0.35, max_tokens=8192
                        )
                        partes_ebook.append(
                            f"---NOVA_PAGINA---\n\n## Capítulo {idx}\n\n{cap_texto}"
                        )
                        barra_progresso.progress(idx / len(blocos_topicos))

                    status_txt.info("Montando fechamento e mapa geral de revisão...")
                    prompt_fechamento = (
                        f"Com base no e-book '{titulo_final}' ({banca_ativa}), escreva uma seção final intitulada "
                        "'## Fechamento e Mapa Geral de Revisão' conectando os principais pontos estudados "
                        "e destacando os erros mais comuns que o candidato deve evitar na hora da prova."
                    )
                    fechamento_texto = chamar_gemini(
                        prompt_fechamento, temperatura=0.35, max_tokens=4096
                    )
                    partes_ebook.append(f"---NOVA_PAGINA---\n\n{fechamento_texto}")
                    barra_progresso.progress(1.0)
                    status_txt.empty()

                    st.session_state["ebook_conteudo"] = "\n\n".join(partes_ebook)
                    st.session_state["ebook_titulo"] = titulo_final
                    st.rerun()
                except Exception as err:
                    status_txt.empty()
                    st.error(f"Erro ao gerar e-book: {err}")

    if st.session_state["ebook_conteudo"]:
        conteudo_exibicao = st.session_state["ebook_conteudo"].replace(
            "---NOVA_PAGINA---", "\n\n---\n\n"
        )
        pdf_ebook_bytes = gerar_pdf_aula(
            titulo=st.session_state["ebook_titulo"] or "E-book Edital Verticalizado",
            subtitulo=f"Banca/Foco: {banca_ativa}",
            conteudo_md=st.session_state["ebook_conteudo"],
        )

        with st.container(border=True):
            st.download_button(
                label="📄 Baixar E-book Completo em PDF",
                data=pdf_ebook_bytes,
                file_name=f"ebook_edital_{datetime.now().strftime('%Y%m%d_%H%M')}.pdf",
                mime="application/pdf",
                use_container_width=True,
                key="btn_pdf_ebook_verticalizado",
            )
            st.markdown(conteudo_exibicao)


# ==============================================================================
# ABA 4: REVISÃO ESPAÇADA (SRS)
# ==============================================================================
with aba_revisao:
    st.markdown('<div class="secao-rotulo">Retenção de Longo Prazo</div>', unsafe_allow_html=True)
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
                if b2.button("Acertei com esforço (+3 dias)", use_container_width=True):
                    atualizar_revisao(rev_id, max(3, intervalo_r + 2))
                    st.rerun()
                if b3.button("Fácil (Dobrar intervalo)", use_container_width=True):
                    atualizar_revisao(rev_id, max(4, intervalo_r * 2))
                    st.rerun()
