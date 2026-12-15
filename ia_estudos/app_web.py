import os
import json
import sqlite3
from datetime import datetime, timedelta
import streamlit as st
from pypdf import PdfReader
from google import genai
from google.genai import types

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

DB_PATH = "memoria_estudos.db"
MODELOS_FALLBACK = ["gemini-2.5-flash", "gemini-2.0-flash"]


# ==============================================================================
# 1. CONEXÃO COM A API E BANCO DE DADOS LOCAL (REVISÃO ESPAÇADA)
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
            continue

    raise RuntimeError(f"Falha ao consultar a IA nos modelos disponíveis: {ultimo_erro}")


def init_db():
    conn = sqlite3.connect(DB_PATH)
    cur = conn.cursor()
    cur.execute(
        """
        CREATE TABLE IF NOT EXISTS revisoes (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            banca TEXT NOT NULL,
            topico TEXT NOT NULL,
            pergunta TEXT NOT NULL,
            resposta_correta TEXT NOT NULL,
            explicacao TEXT NOT NULL,
            intervalo_dias INTEGER DEFAULT 1,
            proxima_revisao TEXT NOT NULL,
            criado_em TEXT NOT NULL
        )
        """
    )
    conn.commit()
    conn.close()


def salvar_revisao(banca: str, topico: str, pergunta: str, resposta_correta: str, explicacao: str):
    conn = sqlite3.connect(DB_PATH)
    cur = conn.cursor()
    agora = datetime.now()
    proxima = (agora + timedelta(days=1)).strftime("%Y-%m-%d")
    cur.execute(
        """
        INSERT INTO revisoes (banca, topico, pergunta, resposta_correta, explicacao, intervalo_dias, proxima_revisao, criado_em)
        VALUES (?, ?, ?, ?, ?, 1, ?, ?)
        """,
        (banca, topico, pergunta, resposta_correta, explicacao, proxima, agora.strftime("%Y-%m-%d %H:%M")),
    )
    conn.commit()
    conn.close()


def listar_revisoes_pendentes():
    conn = sqlite3.connect(DB_PATH)
    cur = conn.cursor()
    hoje = datetime.now().strftime("%Y-%m-%d")
    cur.execute(
        """
        SELECT id, banca, topico, pergunta, resposta_correta, explicacao, intervalo_dias, proxima_revisao
        FROM revisoes
        WHERE proxima_revisao <= ?
        ORDER BY proxima_revisao ASC, id ASC
        """,
        (hoje,),
    )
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
    arquivo_pdf = st.file_uploader("Enviar apostila, lei ou resumo em PDF", type=["pdf"])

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
        st.info("Nenhum PDF carregado. Você pode estudar por tema livre ou enviar um PDF.")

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
