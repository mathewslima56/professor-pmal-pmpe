import json
import os
import sqlite3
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

DB_PATH = (
    "/tmp/memoria_estudos.db"
    if os.path.isdir("/tmp") and os.name != "nt"
    else "memoria_estudos.db"
)
MODELOS_FALLBACK = ["gemini-2.5-flash", "gemini-2.0-flash"]


# ==============================================================================
# 1. CONEXÃO COM A API E BANCO DE DADOS (REVISÃO ESPAÇADA)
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
        "SELECT name FROM sqlite_master WHERE type='table' AND name='revisoes'"
    )
    tabela_existe = cur.fetchone() is not None

    if tabela_existe:
        cur.execute("PRAGMA table_info(revisoes)")
        colunas = {row[1] for row in cur.fetchall()}
        if "pergunta" not in colunas:
            cur.execute("DROP TABLE revisoes")
            tabela_existe = False

    cur.execute(
        """
        CREATE TABLE IF NOT EXISTS revisoes (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            banca TEXT NOT NULL DEFAULT 'PMAL (Cebraspe — Certo/Errado)',
            topico TEXT NOT NULL DEFAULT 'Geral',
            pergunta TEXT NOT NULL,
            resposta_correta TEXT NOT NULL DEFAULT '',
            explicacao TEXT NOT NULL DEFAULT '',
            intervalo_dias INTEGER DEFAULT 1,
            proxima_revisao TEXT NOT NULL,
            criado_em TEXT NOT NULL
        )
        """
    )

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
    cur.execute(
        """
        INSERT INTO revisoes (
            banca, topico, pergunta, resposta_correta, explicacao,
            intervalo_dias, proxima_revisao, criado_em
        )
        VALUES (?, ?, ?, ?, ?, 1, ?, ?)
        """,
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
            paginas.
