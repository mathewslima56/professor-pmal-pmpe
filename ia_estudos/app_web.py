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

DB_PATH = (
    "/tmp/memoria_estudos.db"
    if os.path.isdir("/tmp") and os.name != "nt"
    else "memoria_estudos.db"
)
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
    """Gera um arquivo PDF válido com paginação automática para salvar a aula."""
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
        ORDER BY proxima_
