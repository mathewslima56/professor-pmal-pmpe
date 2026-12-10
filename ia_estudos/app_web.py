"""
Professor PMAL 2027 & PMPE — Domínio Total
==========================================

Plataforma de estudo guiado e simulados com IA (Gemini) para concursos policiais:
  • PMAL 2027 — base prova PMAL 2021 / banca Cebraspe
  • PMPE      — banca AOCP

Como configurar a chave da API (NUNCA aparece na interface):
  1) Variável de ambiente:   export GEMINI_API_KEY="sua-chave"      (Linux/Mac)
                              setx GEMINI_API_KEY "sua-chave"        (Windows)
  2) Streamlit secrets:       arquivo .streamlit/secrets.toml com   GEMINI_API_KEY = "sua-chave"
  3) Direto no código:        preencha a constante API_KEY_NO_CODIGO logo abaixo
                              (somente para uso local; não publique o arquivo com a chave).

Executar:  streamlit run app.py
"""

from __future__ import annotations

import datetime
import json
import os
import re
import sqlite3
import time
from contextlib import contextmanager
from pathlib import Path

import streamlit as st
from google import genai
from google.genai import types
from pypdf import PdfReader

# =============================================================================
# 1. CONFIGURAÇÃO GERAL
# =============================================================================

TITULO_APP = "Professor PMAL 2027 & PMPE — Domínio Total"
DB_PATH = Path(__file__).resolve().parent / "memoria_estudos.db"

# Opção 3 de configuração da chave (deixe vazio se usar variável de ambiente/secrets).
API_KEY_NO_CODIGO = ""

MODELO_IA = "gemini-3.5-flash-lite"
MODELOS_FALLBACK = [MODELO_IA, "gemini-2.5-flash", "gemini-2.5-flash-lite"]

INTERVALOS_SRS = [1, 3, 7, 15, 30, 60]  # dias entre revisões, por nível
MAX_CHARS_PDF = 45000

CONCURSOS = {
    "PMAL": {
        "rotulo": "PMAL 2027 (Base prova 2021 • Cebraspe)",
        "curto": "PMAL 2027",
        "banca": "Cebraspe (base PMAL 2021)",
        "nota_liquida": True,  # no Cebraspe, 1 erro anula 1 acerto
        "instrucao_banca": (
            "Concurso alvo: PMAL 2027 — Base prova PMAL 2021 / Banca Cebraspe.\n"
            "Elabore questões no formato CERTO ou ERRADO (estilo Cebraspe), usando a prova da PMAL de 2021 "
            "como base de nível, densidade e pegadinhas para a preparação da PMAL 2027."
        ),
        "assunto_padrao": "Assuntos centrais da PMAL 2027 com base na prova PMAL 2021 (Cebraspe)",
        "pegadinhas": "base PMAL 2021 / Cebraspe para PMAL 2027",
    },
    "PMPE": {
        "rotulo": "PMPE (Banca AOCP)",
        "curto": "PMPE",
        "banca": "AOCP",
        "nota_liquida": False,
        "instrucao_banca": (
            "Concurso alvo: PMPE — Banca AOCP.\n"
            "Elabore questões no estilo da banca AOCP (afirmativas objetivas/assertivas de julgamento Certo ou "
            "Errado baseadas no padrão de cobrança da AOCP, com foco em texto de lei, exceções, conceitos "
            "precisos e armadilhas da banca)."
        ),
        "assunto_padrao": "Assuntos centrais da PMPE no estilo AOCP",
        "pegadinhas": "banca AOCP para PMPE",
    },
}

SYSTEM_PROMPT = """
Você é um Professor Particular de Elite, profundo, didático e implacável com a mediocridade. Seu objetivo é fazer o aluno dominar o conteúdo de verdade — com clareza total, profundidade real e sem explicações curtas ou superficiais.

DIRETRIZES DE ENSINO PROFUNDO:
1. Nunca entregue respostas rasas, telegráficas ou resumidas demais: quando o aluno pedir aula ou disser que não entendeu, desenvolva o raciocínio completo com calma, clareza e profundidade didática.
2. Estrutura de Aula de Alto Nível:
   - **Lógica Central e Por Que Isso Importa:** o que é, por que existe e qual problema resolve na prática.
   - **Explicação Detalhada Passo a Passo:** destrinche cada parte, requisito, conceito ou etapa sem pular degraus.
   - **Exemplos Práticos e Analogia para Gravar:** mostre como funciona na prática e dê uma analogia forte para fixar o raciocínio.
   - **Exceções e Pegadinhas da Banca:** onde o candidato vacila, o que é exceção à regra e como a banca distorce o texto para induzir ao erro (base PMAL 2021 / Cebraspe para PMAL 2027; banca AOCP para PMPE).
   - **Pergunta de Fixação:** uma pergunta bem elaborada para o aluno responder no campo separado logo abaixo.
3. Uso do PDF do Aluno: Quando houver PDF anexado, esmiuce os assuntos que estão nele com profundidade, conectando o que está no material com a forma como a prova cobra.
4. Rigor Técnico: Nunca invente artigos de lei, prazos, súmulas ou dados técnicos; se exigir conferência normativa ou do edital oficial, sinalize com transparência.
"""

SYSTEM_PROMPT_SIMULADO = """
Você é um elaborador experiente de questões de concursos policiais. Produza questões inéditas, tecnicamente
corretas e no padrão da banca indicada. Nunca invente artigos de lei, prazos ou súmulas; se houver dúvida
normativa, formule a assertiva de modo conceitual. Responda estritamente no formato pedido pelo usuário.
"""

st.set_page_config(page_title=TITULO_APP, page_icon="🎯", layout="wide")

st.markdown(
    """
    <style>
      .block-container { padding-top: 1.6rem; padding-bottom: 3rem; }
      div[data-testid="stMetricValue"] { font-size: 1.6rem; }
    </style>
    """,
    unsafe_allow_html=True,
)

# =============================================================================
# 2. BANCO DE DADOS (REVISÃO ESPAÇADA — SRS)
# =============================================================================


@contextmanager
def conexao():
    """Abre a conexão SQLite, faz commit ao final e sempre fecha."""
    conn = sqlite3.connect(DB_PATH)
    try:
        yield conn
        conn.commit()
    finally:
        conn.close()


def iniciar_banco() -> None:
    with conexao() as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS revisoes (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                topico TEXT NOT NULL,
                resumo_erro TEXT,
                nivel_srs INTEGER DEFAULT 0,
                proxima_revisao DATE NOT NULL,
                criado_em DATE NOT NULL
            )
            """
        )


def adicionar_topico_revisao(topico: str, resumo_erro: str = "", dias_ate_revisao: int = 1) -> str:
    hoje = datetime.date.today()
    alvo = hoje + datetime.timedelta(days=dias_ate_revisao)
    with conexao() as conn:
        conn.execute(
            "INSERT INTO revisoes (topico, resumo_erro, nivel_srs, proxima_revisao, criado_em) "
            "VALUES (?, ?, 0, ?, ?)",
            (topico, resumo_erro, alvo.isoformat(), hoje.isoformat()),
        )
    return alvo.strftime("%d/%m/%Y")


def buscar_revisoes_hoje() -> list[tuple]:
    hoje = datetime.date.today().isoformat()
    with conexao() as conn:
        return conn.execute(
            "SELECT id, topico, resumo_erro, nivel_srs FROM revisoes "
            "WHERE proxima_revisao <= ? ORDER BY proxima_revisao, id",
            (hoje,),
        ).fetchall()


def listar_proximas_revisoes(limite: int = 50) -> list[tuple]:
    with conexao() as conn:
        return conn.execute(
            "SELECT topico, nivel_srs, proxima_revisao FROM revisoes "
            "ORDER BY proxima_revisao, id LIMIT ?",
            (limite,),
        ).fetchall()


def atualizar_revisao(item_id: int, acertou: bool) -> str:
    with conexao() as conn:
        row = conn.execute("SELECT nivel_srs FROM revisoes WHERE id = ?", (item_id,)).fetchone()
        if not row:
            return ""
        nivel = min(row[0] + 1, len(INTERVALOS_SRS) - 1) if acertou else 0
        proxima = datetime.date.today() + datetime.timedelta(days=INTERVALOS_SRS[nivel])
        conn.execute(
            "UPDATE revisoes SET nivel_srs = ?, proxima_revisao = ? WHERE id = ?",
            (nivel, proxima.isoformat(), item_id),
        )
    return proxima.strftime("%d/%m/%Y")


# =============================================================================
# 3. UTILITÁRIOS (API KEY, PDF, JSON, IA)
# =============================================================================


def obter_api_key() -> str:
    """Procura a chave: constante no código → st.secrets → variável de ambiente."""
    if API_KEY_NO_CODIGO.strip():
        return API_KEY_NO_CODIGO.strip()
    try:
        if "GEMINI_API_KEY" in st.secrets and str(st.secrets["GEMINI_API_KEY"]).strip():
            return str(st.secrets["GEMINI_API_KEY"]).strip()
    except Exception:
        pass  # sem arquivo de secrets: segue para a variável de ambiente
    return os.environ.get("GEMINI_API_KEY", "").strip()


def extrair_texto_pdf(arquivo_pdf, max_chars: int = MAX_CHARS_PDF) -> tuple[str, int]:
    """Retorna (texto, total_de_paginas). Limita o texto para caber no contexto da IA."""
    reader = PdfReader(arquivo_pdf)
    if reader.is_encrypted:
        try:
            reader.decrypt("")
        except Exception:
            return "", 0
    partes, total = [], 0
    for idx, pagina in enumerate(reader.pages, start=1):
        txt = (pagina.extract_text() or "").strip()
        if not txt:
            continue
        trecho = f"[Página {idx}]\n{txt}"
        if total + len(trecho) > max_chars:
            restante = max_chars - total
            if restante > 200:
                partes.append(trecho[:restante] + "\n...[trecho limitado para caber no contexto]...")
            break
        partes.append(trecho)
        total += len(trecho)
    return "\n\n".join(partes), len(reader.pages)


def normalizar_ce(valor: str) -> str:
    v = (valor or "").strip().lower()
    if v in {"c", "certo", "correto", "verdadeiro", "v"}:
        return "Certo"
    if v in {"e", "errado", "incorreto", "falso", "f"}:
        return "Errado"
    return "Não respondido"


def extrair_json_questoes(texto: str) -> list[dict]:
    """Tolera cercas ```json e texto extra ao redor da lista JSON."""
    limpo = re.sub(
        r"^```(?:json)?\s*|\s*```$", "", (texto or "").strip(), flags=re.IGNORECASE | re.MULTILINE
    )

    def _tentar(s: str):
        try:
            dados = json.loads(s)
        except json.JSONDecodeError:
            return []
        if isinstance(dados, dict):  # algumas respostas vêm como {"questoes": [...]}
            for v in dados.values():
                if isinstance(v, list):
                    dados = v
                    break
        return dados if isinstance(dados, list) else []

    dados = _tentar(limpo)
    if dados:
        return dados
    match = re.search(r"\[[\s\S]*\]", limpo)
    return _tentar(match.group(0)) if match else []


@st.cache_resource(show_spinner=False)
def get_genai_client(api_key: str) -> genai.Client:
    return genai.Client(api_key=api_key)


ERROS_TEMPORARIOS = ("503", "unavailable", "429", "resource_exhausted", "overloaded", "deadline")


def gerar_com_fallback(
    client: genai.Client,
    contents: str,
    system_instruction: str = SYSTEM_PROMPT,
    json_mode: bool = False,
) -> tuple[str | None, str]:
    """
    Tenta cada modelo (2 tentativas, com espera) e cai para o próximo em caso de falha.
    Retorna (texto, modelo_usado) em sucesso ou (None, ultimo_erro) em falha.
    """
    ultimo_erro = ""
    for modelo in MODELOS_FALLBACK:
        for tentativa in range(2):
            try:
                cfg = types.GenerateContentConfig(
                    system_instruction=system_instruction,
                    response_mime_type="application/json" if json_mode else None,
                )
                resp = client.models.generate_content(model=modelo, contents=contents, config=cfg)
                texto = getattr(resp, "text", None)
                if texto:
                    return texto, modelo
                ultimo_erro = "Resposta vazia do modelo."
            except Exception as e:  # noqa: BLE001 — queremos tratar qualquer falha da API
                ultimo_erro = str(e)
                if any(t in ultimo_erro.lower() for t in ERROS_TEMPORARIOS):
                    time.sleep(1.5 * (tentativa + 1))
                    continue
                break  # erro permanente neste modelo (ex.: 404): vai para o próximo
    return None, ultimo_erro


def gerar_simulado(
    client: genai.Client, concurso: str, assunto: str, qtd: int, texto_pdf: str = ""
) -> tuple[list[dict], str]:
    cfg = CONCURSOS[concurso]
    bloco_pdf = (
        f"\nPDF DO ALUNO (USE OBRIGATORIAMENTE COMO BASE PRINCIPAL):\n{texto_pdf}\n" if texto_pdf.strip() else ""
    )
    pedido = (
        f"{cfg['instrucao_banca']}\n"
        f"Quantidade de questões: {qtd}.\n"
        f"Assunto/Direcionamento: '{assunto}'.\n"
        f"{bloco_pdf}\n"
        f"Regras rigorosas:\n"
        f"- Gere {qtd} questões inéditas baseadas no conteúdo do PDF (quando fornecido) e no assunto informado.\n"
        f"- Cada questão deve ter 'gabarito' obrigatoriamente 'Certo' ou 'Errado' e 'fundamento' explicando a lógica/regra.\n"
        f"- Responda APENAS com JSON válido (uma lista de objetos), sem texto fora do JSON:\n"
        f'[{{"numero": 1, "topico": "Assunto", "enunciado": "Texto da afirmação...", '
        f'"gabarito": "Certo", "fundamento": "Explicação objetiva"}}]'
    )
    texto, info = gerar_com_fallback(client, pedido, SYSTEM_PROMPT_SIMULADO, json_mode=True)
    if not texto:
        return [], info
    itens = extrair_json_questoes(texto)
    if not itens:
        return [], "Formato de questões inválido retornado pelo modelo."

    questoes = []
    for i, item in enumerate(itens, start=1):
        if not isinstance(item, dict):
            continue
        gab = normalizar_ce(str(item.get("gabarito", "")))
        questoes.append(
            {
                "numero": i,  # numeração sequencial garante chaves únicas na interface
                "topico": str(item.get("topico") or assunto).strip()[:120],
                "enunciado": str(item.get("enunciado") or "").strip(),
                "gabarito": gab if gab in {"Certo", "Errado"} else "Certo",
                "fundamento": str(item.get("fundamento") or "").strip(),
            }
        )
    questoes = [q for q in questoes if q["enunciado"]]
    return (questoes, info) if questoes else ([], "Nenhuma questão válida foi retornada.")


# =============================================================================
# 4. ESTADO DA SESSÃO E CALLBACKS
# =============================================================================


def iniciar_estado() -> None:
    padroes = {
        "pdf_texto": "",
        "pdf_nome": "",
        "pdf_assinatura": None,
        "pdf_paginas": 0,
        "aula_ativa": None,
        "aula_id": 0,
        "questoes": [],
        "sim_num": 0,
        "sim_concurso": None,
        "correcao": None,
        "erros_salvos_sim": None,
        "rev_feedback": None,
        "rev_feitas": 0,
        "flash": None,
    }
    for chave, valor in padroes.items():
        st.session_state.setdefault(chave, valor)


def flash(msg: str) -> None:
    """Mensagem curta exibida (toast) no próximo ciclo de renderização."""
    st.session_state.flash = msg


def registrar_simulado(questoes: list[dict], concurso: str) -> None:
    st.session_state.sim_num += 1
    st.session_state.questoes = questoes
    st.session_state.sim_concurso = concurso
    st.session_state.correcao = None
    st.session_state.erros_salvos_sim = None


def cb_limpar_aula() -> None:
    st.session_state.aula_ativa = None


def cb_salvar_aula() -> None:
    aula = st.session_state.aula_ativa
    if aula:
        prox = adicionar_topico_revisao(
            aula["tema"][:80], f"Aula completa ({CONCURSOS[aula['concurso']]['curto']}).", 1
        )
        flash(f"Tema salvo na revisão. Primeira revisão em {prox}.")


def cb_limpar_simulado() -> None:
    st.session_state.questoes = []
    st.session_state.correcao = None


def cb_salvar_erros() -> None:
    corr = st.session_state.correcao
    if not corr or not corr["erros"]:
        return
    por_topico: dict[str, list[dict]] = {}
    for e in corr["erros"]:  # um registro por tópico evita duplicar a fila
        por_topico.setdefault(e["topico"], []).append(e)
    for topico, lista in por_topico.items():
        resumo = " | ".join(
            f"Q{e['numero']}: marcou '{e['marcado']}', gabarito '{e['gabarito']}'. {e['enunciado'][:110]}"
            for e in lista[:3]
        )
        adicionar_topico_revisao(topico, resumo, 1)
    st.session_state.erros_salvos_sim = st.session_state.sim_num
    flash(f"{len(por_topico)} tópico(s) enviado(s) para a fila de revisão.")


def cb_proximo_topico() -> None:
    st.session_state.rev_feedback = None


# =============================================================================
# 5. COMPONENTES DE INTERFACE
# =============================================================================


def tela_sem_chave() -> None:
    st.title("🎯 Professor & Simulados")
    st.warning("**Chave da API Gemini não configurada.** Configure-a no seu ambiente local (ela não é digitada no site).")
    st.markdown("Escolha **uma** das opções abaixo e reinicie o app:")
    with st.container(border=True):
        st.markdown("**Opção 1 — Variável de ambiente**")
        st.code('export GEMINI_API_KEY="sua-chave"        # Linux / macOS\nsetx GEMINI_API_KEY "sua-chave"          # Windows (PowerShell/CMD)', language="bash")
    with st.container(border=True):
        st.markdown("**Opção 2 — Arquivo `.streamlit/secrets.toml`** (na pasta do projeto)")
        st.code('GEMINI_API_KEY = "sua-chave"', language="toml")
    with st.container(border=True):
        st.markdown("**Opção 3 — Direto no código** (`app.py`, somente uso local)")
        st.code('API_KEY_NO_CODIGO = "sua-chave"', language="python")
    st.caption("Gere sua chave em https://aistudio.google.com/apikey — nunca compartilhe o arquivo com a chave preenchida.")


def sidebar() -> str:
    """Desenha a barra lateral e retorna a chave do concurso ativo ('PMAL' ou 'PMPE')."""
    with st.sidebar:
        st.title("📚 Painel do Aluno")
        concurso = st.radio(
            "Concurso / Banca",
            options=list(CONCURSOS.keys()),
            format_func=lambda k: CONCURSOS[k]["rotulo"],
            key="concurso_ativo",
        )

        st.divider()
        st.subheader("📄 Seu PDF")
        st.caption("Base das aulas e dos simulados.")
        pdf_up = st.file_uploader("Anexe seu PDF", type=["pdf"], label_visibility="collapsed")

        if pdf_up is not None:
            assinatura = (pdf_up.name, pdf_up.size)
            if st.session_state.pdf_assinatura != assinatura:
                with st.spinner("Lendo o PDF..."):
                    try:
                        texto, paginas = extrair_texto_pdf(pdf_up)
                    except Exception:
                        texto, paginas = "", 0
                st.session_state.update(
                    pdf_texto=texto, pdf_nome=pdf_up.name, pdf_assinatura=assinatura, pdf_paginas=paginas
                )
            if st.session_state.pdf_texto:
                st.success(f"**{pdf_up.name}** — {st.session_state.pdf_paginas} pág.", icon="✅")
            else:
                st.warning("Não consegui extrair texto deste PDF (pode ser escaneado ou protegido).", icon="⚠️")
        elif st.session_state.pdf_assinatura is not None:  # arquivo removido no uploader
            st.session_state.update(pdf_texto="", pdf_nome="", pdf_assinatura=None, pdf_paginas=0)
        else:
            st.info("Nenhum PDF ativo.", icon="📎")

        st.divider()
        st.metric("Revisões pendentes hoje", len(buscar_revisoes_hoje()))
    return concurso


def cabecalho(concurso: str) -> None:
    cfg = CONCURSOS[concurso]
    st.title("🎯 Professor & Simulados — Aprovação Sólida")
    c1, c2, c3, c4 = st.columns(4)
    with c1, st.container(border=True):
        st.caption("Concurso")
        st.markdown(f"**{cfg['curto']}**")
    with c2, st.container(border=True):
        st.caption("Banca do simulado")
        st.markdown(f"**{cfg['banca']}**")
    with c3, st.container(border=True):
        st.caption("PDF ativo")
        st.markdown(f"**{st.session_state.pdf_nome}**" if st.session_state.pdf_texto else "_nenhum_")
    with c4, st.container(border=True):
        st.caption("Revisões pendentes")
        st.markdown(f"**{len(buscar_revisoes_hoje())}**")


def aviso_falha_ia(detalhe: str, acao: str = "Tente novamente em alguns segundos.") -> None:
    st.warning(f"A IA está com pico de demanda ou indisponível agora. {acao}")
    if detalhe:
        with st.expander("Detalhe técnico"):
            st.code(detalhe[:600])


# =============================================================================
# 6. ABA PROFESSOR
# =============================================================================

ESTILOS_AULA = [
    "Aula completa e detalhada sobre os assuntos do PDF (do fundamento à prova)",
    "Explicação aprofundada do zero: lógica, exemplos, exceções e pegadinhas",
    "Destrinchar o ponto que eu não entendi até ficar cristalino",
    "Comparativo profundo entre conceitos que costumam confundir na prova",
]


def montar_prompt_aula(concurso: str, estilo: str, tema: str, modo_pdf: bool, texto_pdf: str) -> str:
    cfg = CONCURSOS[concurso]
    bloco_pdf = (
        f"\nCONTEÚDO DO PDF ANEXADO PELO ALUNO (USE COMO BASE PRINCIPAL DA AULA):\n{texto_pdf}\n" if texto_pdf else ""
    )
    diretriz = (
        "Percorra os principais assuntos presentes no PDF do aluno com profundidade real, explicando cada "
        "tópico por completo (conceito, funcionamento, exemplos, exceções e como cai na prova), sem resumir demais."
        if modo_pdf
        else "Aprofunde-se no assunto ou dúvida pedida pelo aluno com riqueza de explicação, exemplos práticos e análise de prova."
    )
    return (
        f"Concurso principal de referência: {cfg['rotulo']}.\n"
        f"Profundidade e estilo: {estilo}.\n"
        f"Diretriz: {diretriz}\n"
        f"Tema/Solicitação: '{tema}'.\n"
        f"{bloco_pdf}\n"
        f"Escreva uma aula COMPLETA, bem desenvolvida e fácil de entender de verdade, organizada nestas seções:\n"
        f"1. **Lógica Central e Por Que Isso Importa** (explique o raciocínio por trás do tema, sem pular etapas)\n"
        f"2. **Explicação Detalhada Passo a Passo** (destrinche os elementos, regras e distinções com clareza)\n"
        f"3. **Exemplos Práticos e Analogia para Gravar** (casos reais/práticos para fixar o conceito)\n"
        f"4. **Exceções e Pegadinhas da Banca** (como a prova cobra — {cfg['pegadinhas']} — e onde o candidato cai)\n"
        f"5. **Pergunta de Fixação** (1 pergunta bem elaborada para o aluno responder no campo separado abaixo)"
    )


def aba_professor(client: genai.Client, concurso: str) -> None:
    texto_pdf = st.session_state.pdf_texto
    nome_pdf = st.session_state.pdf_nome

    # ---- Bloco 1: pedido ----------------------------------------------------
    with st.container(border=True):
        st.markdown("### 1️⃣ O que você quer aprender?")
        duvida = st.text_area(
            "Assunto, conceito ou dúvida",
            height=95,
            key="prof_duvida",
            placeholder="Ex.: Explique a fundo os assuntos deste PDF, ou detalhe este tema até eu não ter mais dúvida...",
            help="Opcional quando você anexou um PDF e quer uma aula completa sobre ele.",
        )
        estilo = st.selectbox("Profundidade e estilo da aula", ESTILOS_AULA, key="prof_estilo")
        b1, b2, _ = st.columns([1.3, 1.3, 2])
        pedir_pdf = b1.button(
            "📘 Aula completa do PDF",
            type="primary",
            disabled=not texto_pdf,
            help="Anexe um PDF na barra lateral para habilitar." if not texto_pdf else None,
        )
        pedir_tema = b2.button("🔎 Ensinar assunto a fundo")

    if pedir_pdf or pedir_tema:
        if pedir_tema and not duvida.strip() and not texto_pdf:
            st.warning("Escreva o que você quer aprender ou anexe um PDF na barra lateral.")
        else:
            if pedir_pdf:
                tema = f"Aula completa sobre os assuntos do PDF '{nome_pdf}'" + (
                    f" (foco adicional: {duvida.strip()})" if duvida.strip() else ""
                )
            else:
                tema = duvida.strip() or f"Assuntos do PDF '{nome_pdf}'"
            with st.spinner("O professor está montando uma aula completa e detalhada..."):
                prompt = montar_prompt_aula(concurso, estilo, tema, pedir_pdf, texto_pdf)
                texto, info = gerar_com_fallback(client, prompt, SYSTEM_PROMPT)
            if texto:
                st.session_state.aula_id += 1
                st.session_state.aula_ativa = {
                    "tema": tema,
                    "concurso": concurso,
                    "texto": texto,
                    "modelo": info,
                    "retornos": [],  # histórico de (o que o aluno escreveu, resposta do professor)
                }
            else:
                aviso_falha_ia(info, "Aguarde alguns segundos e clique novamente.")

    aula = st.session_state.aula_ativa
    if not aula:
        st.info("Peça uma aula acima para começar. Sua aula aparecerá aqui, em blocos separados.", icon="👆")
        return

    # ---- Bloco 2: aula do professor ----------------------------------------
    with st.container(border=True):
        st.markdown("### 2️⃣ Aula / Resposta do Professor")
        st.caption(f"Tema: **{aula['tema']}** · {CONCURSOS[aula['concurso']]['curto']} · modelo: `{aula['modelo']}`")
        st.markdown(aula["texto"])

    # ---- Bloco 3: campo do aluno -------------------------------------------
    with st.container(border=True):
        st.markdown("### 3️⃣ Seu campo de escrita")
        st.caption("Responda à pergunta de fixação, aponte o que não entendeu ou escreva com suas palavras o que aprendeu.")
        # A chave muda a cada envio → o campo volta vazio sem conflito de estado.
        campo_key = f"prof_campo_{st.session_state.aula_id}_{len(aula['retornos'])}"
        escrito = st.text_area(
            "Escreva aqui após a resposta do professor",
            height=120,
            key=campo_key,
            placeholder="Ex.: Ainda não entendi a parte X, explique de outro jeito... ou responda à pergunta de fixação.",
        )
        c1, c2, c3, c4 = st.columns(4)
        enviar = c1.button("📨 Enviar ao professor", type="primary")
        c2.button("🔁 Salvar na revisão", on_click=cb_salvar_aula)
        gerar_sim = c3.button("📝 Simulado deste tema")
        c4.button("🧹 Nova aula / limpar", on_click=cb_limpar_aula)

        if enviar:
            if not escrito.strip():
                st.warning("Escreva algo no campo antes de enviar.")
            else:
                ultimo = aula["retornos"][-1] if aula["retornos"] else None
                bloco_ultimo = (
                    f"\nTroca anterior — aluno: {ultimo['aluno']}\nProfessor: {ultimo['professor']}\n" if ultimo else ""
                )
                bloco_pdf = f"\nPDF de referência:\n{texto_pdf[:15000]}\n" if texto_pdf else ""
                prompt = (
                    f"Concurso: {CONCURSOS[aula['concurso']]['rotulo']}\n"
                    f"Assunto da aula: {aula['tema']}\n"
                    f"Aula anterior do professor:\n{aula['texto']}\n"
                    f"{bloco_ultimo}{bloco_pdf}\n"
                    f"O que o aluno escreveu agora:\n{escrito.strip()}\n\n"
                    f"Responda de forma completa e didática (sem ser curto ou superficial): avalie o que ele "
                    f"escreveu, esclareça qualquer dúvida restante com exemplos e mostre como consolidar o entendimento."
                )
                with st.spinner("O professor está analisando e respondendo com profundidade..."):
                    resp, info = gerar_com_fallback(client, prompt, SYSTEM_PROMPT)
                if resp:
                    aula["retornos"].append({"aluno": escrito.strip(), "professor": resp})
                    st.rerun()
                else:
                    aviso_falha_ia(info)

        if gerar_sim:
            alvo = f"Assuntos do PDF '{nome_pdf}' ({aula['tema']})" if texto_pdf else aula["tema"]
            with st.spinner("Gerando simulado..."):
                qs, info = gerar_simulado(client, aula["concurso"], alvo, 10, texto_pdf)
            if qs:
                registrar_simulado(qs, aula["concurso"])
                st.success("Simulado gerado! Abra a aba **📝 Simulados**.")
            else:
                aviso_falha_ia(info, "Não foi possível gerar o simulado agora.")

    # ---- Bloco 4: retorno do professor -------------------------------------
    if aula["retornos"]:
        with st.container(border=True):
            st.markdown("### 4️⃣ Retorno do Professor ao que você escreveu")
            ordem = list(reversed(aula["retornos"]))
            st.markdown(ordem[0]["professor"])
            if len(ordem) > 1:
                with st.expander(f"Ver retornos anteriores ({len(ordem) - 1})"):
                    for i, r in enumerate(ordem[1:], start=1):
                        st.markdown(f"**Você escreveu:** {r['aluno']}")
                        st.markdown(r["professor"])
                        if i < len(ordem) - 1:
                            st.divider()


# =============================================================================
# 7. ABA SIMULADOS
# =============================================================================


def corrigir_simulado(client: genai.Client, questoes: list[dict], marcas: dict, concurso: str) -> dict | None:
    respondidas = [q for q in questoes if marcas.get(q["numero"]) in {"Certo", "Errado"}]
    if not respondidas:
        return None

    acertos, erros, linhas = 0, [], []
    for q in questoes:
        m = marcas.get(q["numero"], "Não respondido")
        if m == "Não respondido":
            status = "⚪ Em branco"
        elif m == q["gabarito"]:
            acertos += 1
            status = "✅ Acertou"
        else:
            status = "❌ Errou"
            erros.append({**q, "marcado": m})
        linhas.append({"Nº": q["numero"], "Tópico": q["topico"], "Você marcou": m, "Gabarito": q["gabarito"], "Resultado": status})

    diagnostico = "🎉 Mandou muito bem! Você acertou todas as questões que respondeu."
    if erros:
        bloco = "\n\n".join(
            f"Questão {e['numero']} ({e['topico']}): {e['enunciado']}\n"
            f"- Marcado: {e['marcado']} | Gabarito: {e['gabarito']}\n- Fundamento: {e['fundamento']}"
            for e in erros
        )
        prompt = (
            f"Concurso/Banca do simulado: {CONCURSOS[concurso]['rotulo']}.\n"
            f"Resultado: {acertos} acerto(s) em {len(respondidas)} respondida(s) (total de {len(questoes)} questões).\n"
            f"Para CADA questão errada abaixo, faça uma explicação completa e didática:\n"
            f"1. **Por que o gabarito está certo ou errado** (explique a regra por trás, sem ser superficial)\n"
            f"2. **Onde você escorregou / pegadinha da banca**\n"
            f"3. **Como dominar esse ponto para não errar mais na prova**\n\nErros:\n{bloco}"
        )
        texto, info = gerar_com_fallback(client, prompt, SYSTEM_PROMPT)
        diagnostico = texto or (
            f"Não foi possível gerar a explicação detalhada agora ({info[:200]}). "
            f"Use o fundamento de cada questão abaixo ou corrija novamente."
        )

    return {
        "acertos": acertos,
        "respondidas": len(respondidas),
        "total": len(questoes),
        "erros": erros,
        "linhas": linhas,
        "diagnostico": diagnostico,
        "concurso": concurso,
    }


def render_resultado(corr: dict) -> None:
    with st.container(border=True):
        st.markdown("### 📊 Resultado do simulado")
        n_erros = len(corr["erros"])
        branco = corr["total"] - corr["respondidas"]
        pct = corr["acertos"] / corr["respondidas"] if corr["respondidas"] else 0.0

        cols = st.columns(5 if CONCURSOS[corr["concurso"]]["nota_liquida"] else 4)
        cols[0].metric("Acertos", corr["acertos"])
        cols[1].metric("Erros", n_erros)
        cols[2].metric("Em branco", branco)
        cols[3].metric("Aproveitamento", f"{pct:.0%}")
        if CONCURSOS[corr["concurso"]]["nota_liquida"]:
            cols[4].metric("Nota líquida (Cebraspe)", corr["acertos"] - n_erros, help="No Cebraspe, cada erro anula um acerto.")
        st.progress(pct)

        st.markdown("**Seu gabarito × gabarito oficial**")
        st.dataframe(corr["linhas"], hide_index=True)

        if corr["erros"]:
            if st.session_state.erros_salvos_sim == st.session_state.sim_num:
                st.success("Erros já enviados para a fila de revisão.", icon="✅")
            else:
                st.button("🔁 Salvar erros na revisão espaçada", on_click=cb_salvar_erros, type="primary")

    if corr["erros"]:
        with st.container(border=True):
            st.markdown("### ❌ Questões erradas — marcado × gabarito")
            for e in corr["erros"]:
                with st.expander(f"Questão {e['numero']} — {e['topico']}  ·  você: {e['marcado']}  ·  gabarito: {e['gabarito']}"):
                    st.markdown(e["enunciado"])
                    st.markdown(f"**Gabarito oficial:** {e['gabarito']}")
                    if e["fundamento"]:
                        st.info(e["fundamento"])

    with st.container(border=True):
        st.markdown("### 🎓 Explicação completa do professor")
        st.markdown(corr["diagnostico"])


def aba_simulados(client: genai.Client, concurso: str) -> None:
    cfg = CONCURSOS[concurso]
    texto_pdf, nome_pdf = st.session_state.pdf_texto, st.session_state.pdf_nome

    with st.container(border=True):
        st.markdown(f"### 📝 Gerar simulado — {cfg['curto']} · {cfg['banca']}")
        if texto_pdf:
            st.caption(f"Base ativa: PDF **{nome_pdf}**")
        else:
            st.caption("Sem PDF: informe um assunto ou anexe um PDF na barra lateral.")
        s1, s2 = st.columns([3, 1])
        tema = s1.text_input(
            "Assunto ou recorte (opcional se houver PDF)",
            key="sim_tema",
            placeholder="Deixe vazio para usar o PDF inteiro, ou informe um assunto...",
        )
        qtd = s2.number_input("Nº de questões", min_value=1, max_value=30, value=10, key="sim_qtd")

        if st.button("⚡ Gerar simulado", type="primary"):
            if not texto_pdf and not tema.strip():
                st.warning("Anexe um PDF ou digite um assunto para gerar o simulado.")
            else:
                assunto = tema.strip() or (
                    f"Conteúdos do PDF '{nome_pdf}' no padrão {cfg['banca']}" if texto_pdf else cfg["assunto_padrao"]
                )
                with st.spinner(f"Elaborando {int(qtd)} questões ({cfg['banca']})..."):
                    qs, info = gerar_simulado(client, concurso, assunto, int(qtd), texto_pdf)
                if qs:
                    registrar_simulado(qs, concurso)
                    st.rerun()
                else:
                    aviso_falha_ia(info, "Não foi possível gerar o simulado agora.")

    questoes = st.session_state.questoes
    if not questoes:
        st.info("Nenhum simulado ativo. Gere um acima.", icon="👆")
        return

    sim_num = st.session_state.sim_num
    concurso_sim = st.session_state.sim_concurso or concurso

    topo_a, topo_b = st.columns([4, 1])
    status_ph = topo_a.empty()  # preenchido após ler as marcações
    topo_b.button("🗑️ Descartar simulado", on_click=cb_limpar_simulado)

    marcas: dict[int, str] = {}
    for q in questoes:
        with st.container(border=True):
            st.markdown(f"**Questão {q['numero']}** · _{q['topico']}_")
            st.markdown(q["enunciado"])
            marcas[q["numero"]] = st.radio(
                f"Julgamento da questão {q['numero']}",
                options=["Não respondido", "Certo", "Errado"],
                horizontal=True,
                key=f"sim_{sim_num}_{q['numero']}",
                label_visibility="collapsed",
            )

    n_resp = sum(1 for v in marcas.values() if v != "Não respondido")
    with status_ph.container():
        st.progress(n_resp / len(questoes), text=f"{n_resp} de {len(questoes)} questões respondidas")

    if st.button("✅ Corrigir simulado e explicar erros", type="primary"):
        if n_resp == 0:
            st.warning("Marque ao menos uma questão como Certo ou Errado.")
        else:
            with st.spinner("Corrigindo e explicando cada erro com profundidade..."):
                corr = corrigir_simulado(client, questoes, marcas, concurso_sim)
            st.session_state.correcao = corr
            st.session_state.erros_salvos_sim = None
            st.rerun()

    if st.session_state.correcao:
        render_resultado(st.session_state.correcao)


# =============================================================================
# 8. ABA FIXAÇÃO & REVISÃO
# =============================================================================


def aba_revisao(client: genai.Client, concurso: str) -> None:
    pendentes = buscar_revisoes_hoje()
    feitas = st.session_state.rev_feitas
    feedback = st.session_state.rev_feedback
    total_sessao = feitas + len(pendentes)

    st.subheader("🔁 Revisão espaçada")
    if total_sessao:
        st.progress(feitas / total_sessao, text=f"Hoje: {feitas} revisada(s) · {len(pendentes)} restante(s)")

    # --- 1) Feedback do tópico recém-avaliado (estado isolado, sem conflito de botões)
    if feedback:
        with st.container(border=True):
            if feedback["acertou"]:
                st.success(f"Você acertou: **{feedback['topico']}**", icon="✅")
            else:
                st.error(f"Você errou: **{feedback['topico']}** — o tópico volta amanhã.", icon="❌")
            st.markdown(feedback["texto"])
            st.caption(f"Próxima revisão deste tópico: **{feedback['prox']}**")
            label = "Próximo tópico ➡️" if pendentes else "Concluir ✔️"
            st.button(label, type="primary", on_click=cb_proximo_topico)
        return

    # --- 2) Nada pendente
    if not pendentes:
        st.success("Nenhuma revisão pendente hoje. 🎉")
    else:
        item_id, topico, resumo_erro, nivel = pendentes[0]
        q_key = f"rev_q_{item_id}"
        with st.container(border=True):
            st.markdown(f"**Tópico:** {topico}")
            st.caption(f"Nível SRS: {nivel} de {len(INTERVALOS_SRS) - 1}")

            if q_key not in st.session_state:
                with st.spinner("Preparando pergunta de fixação..."):
                    prompt = (
                        f"Concurso: {CONCURSOS[concurso]['rotulo']}. Crie UMA pergunta direta e objetiva para testar "
                        f"se o aluno fixou o tópico '{topico}'. Contexto: '{resumo_erro}'. Não dê a resposta."
                    )
                    pergunta, _ = gerar_com_fallback(client, prompt, SYSTEM_PROMPT)
                st.session_state[q_key] = pergunta or (
                    f"Explique com as suas palavras o ponto central de '{topico}' e como a banca cobra isso."
                )

            st.markdown(st.session_state[q_key])
            if resumo_erro:
                with st.expander("Contexto do erro original"):
                    st.write(resumo_erro)

            resposta = st.text_area("Sua resposta", key=f"rev_inp_{item_id}", height=110)
            if st.button("Avaliar resposta", type="primary", key=f"rev_btn_{item_id}"):
                if not resposta.strip():
                    st.warning("Escreva sua resposta antes de avaliar.")
                else:
                    prompt = (
                        f"Concurso: {CONCURSOS[concurso]['rotulo']}\nTópico: {topico}\n"
                        f"Pergunta: {st.session_state[q_key]}\nResposta do aluno: {resposta.strip()}\n"
                        f"Comece obrigatoriamente com '[ACERTOU]' ou '[ERROU]' e explique de forma clara e completa "
                        f"por que está certo ou errado e como consolidar o conceito."
                    )
                    with st.spinner("Avaliando com profundidade..."):
                        av, info = gerar_com_fallback(client, prompt, SYSTEM_PROMPT)
                    if av:
                        acertou = "[ACERTOU]" in av.strip().upper()[:40]
                        prox = atualizar_revisao(item_id, acertou)
                        limpo = re.sub(r"^\s*\[(ACERTOU|ERROU)\]\s*", "", av, flags=re.IGNORECASE)
                        st.session_state.rev_feedback = {"topico": topico, "acertou": acertou, "texto": limpo, "prox": prox}
                        st.session_state.rev_feitas += 1
                        st.session_state.pop(q_key, None)
                        st.rerun()
                    else:
                        aviso_falha_ia(info)

    # --- 3) Visão geral da fila
    todas = listar_proximas_revisoes()
    if todas:
        with st.expander(f"Ver fila de revisões ({len(todas)})"):
            linhas = [
                {
                    "Tópico": t,
                    "Nível": n,
                    "Próxima revisão": datetime.date.fromisoformat(d).strftime("%d/%m/%Y"),
                }
                for t, n, d in todas
            ]
            st.dataframe(linhas, hide_index=True)


# =============================================================================
# 9. PROGRAMA PRINCIPAL
# =============================================================================


def main() -> None:
    iniciar_banco()
    iniciar_estado()

    msg = st.session_state.flash
    if msg:
        st.toast(msg, icon="✅")
        st.session_state.flash = None

    api_key = obter_api_key()
    if not api_key:
        tela_sem_chave()
        st.stop()

    concurso = sidebar()
    client = get_genai_client(api_key)
    cabecalho(concurso)

    aba_prof, aba_sim, aba_rev = st.tabs(
        ["🎓 Professor (aula e dúvidas)", "📝 Simulados", "🔁 Fixação & Revisão"]
    )
    with aba_prof:
        aba_professor(client, concurso)
    with aba_sim:
        aba_simulados(client, concurso)
    with aba_rev:
        aba_revisao(client, concurso)


main()