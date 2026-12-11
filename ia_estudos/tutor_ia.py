import io
import json
import os
import sqlite3
from typing import Any, Dict, List, Optional

from google import genai
from google.genai import types
from pypdf import PdfReader


MODELO_PADRAO = "gemini-3.5-flash-lite"


def obter_chave_api() -> Optional[str]:
    chave = os.environ.get("GEMINI_API_KEY", "").strip()
    return chave if chave else None


def obter_cliente() -> genai.Client:
    chave = obter_chave_api()
    if not chave:
        raise ValueError("Chave GEMINI_API_KEY não configurada no ambiente.")
    return genai.Client(api_key=chave)


def _executar_geracao(
    client: genai.Client,
    contents: str,
    system_instruction: str,
    usar_busca: bool = False,
    json_output: bool = False,
) -> str:
    config_kwargs: Dict[str, Any] = {
        "system_instruction": system_instruction,
    }
    if json_output:
        config_kwargs["response_mime_type"] = "application/json"
    if usar_busca:
        config_kwargs["tools"] = [{"google_search": {}}]

    try:
        resp = client.models.generate_content(
            model=MODELO_PADRAO,
            contents=contents,
            config=types.GenerateContentConfig(**config_kwargs),
        )
        return (resp.text or "").strip()
    except Exception as exc:
        msg = str(exc)
        if usar_busca and ("429" in msg or "RESOURCE_EXHAUSTED" in msg):
            config_kwargs.pop("tools", None)
            try:
                resp = client.models.generate_content(
                    model=MODELO_PADRAO,
                    contents=contents,
                    config=types.GenerateContentConfig(**config_kwargs),
                )
                return (resp.text or "").strip()
            except Exception as exc2:
                msg = str(exc2)

        if "429" in msg or "RESOURCE_EXHAUSTED" in msg:
            raise RuntimeError(
                "Cota da API Gemini esgotada (429 RESOURCE_EXHAUSTED). "
                "Verifique seu limite em ai.dev/rate-limit ou gere uma GEMINI_API_KEY "
                "em um novo projeto do Google AI Studio e atualize no Environment do Render."
            ) from exc
        raise


def inicializar_banco(caminho_db: str = "memoria_estudos.db") -> None:
    conn = sqlite3.connect(caminho_db)
    cur = conn.cursor()
    cur.execute(
        """
        CREATE TABLE IF NOT EXISTS edital_verticalizado (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            concurso_chave TEXT NOT NULL,
            titulo_edital TEXT NOT NULL,
            estrutura_json TEXT NOT NULL,
            texto_completo TEXT NOT NULL,
            atualizado_em TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
        """
    )
    cur.execute(
        """
        CREATE TABLE IF NOT EXISTS historico_estudos (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            modo TEXT NOT NULL,
            concurso_chave TEXT NOT NULL,
            assunto TEXT NOT NULL,
            resposta TEXT NOT NULL,
            criado_em TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
        """
    )
    conn.commit()
    conn.close()


def registrar_historico(
    modo: str,
    concurso_chave: str,
    assunto: str,
    resposta: str,
    caminho_db: str = "memoria_estudos.db",
) -> None:
    inicializar_banco(caminho_db)
    conn = sqlite3.connect(caminho_db)
    cur = conn.cursor()
    cur.execute(
        """
        INSERT INTO historico_estudos (modo, concurso_chave, assunto, resposta)
        VALUES (?, ?, ?, ?)
        """,
        (modo, concurso_chave, assunto, resposta),
    )
    conn.commit()
    conn.close()


def extrair_texto_pdf(arquivo_bytes: bytes) -> str:
    leitor = PdfReader(io.BytesIO(arquivo_bytes))
    partes: List[str] = []
    for idx, pagina in enumerate(leitor.pages, start=1):
        texto = pagina.extract_text() or ""
        if texto.strip():
            partes.append(f"--- PÁGINA {idx} ---\n{texto.strip()}")
    return "\n\n".join(partes)


def dividir_em_blocos(texto: str, tamanho_bloco: int = 18000) -> List[str]:
    texto = texto.strip()
    if not texto:
        return []
    if len(texto) <= tamanho_bloco:
        return [texto]

    blocos: List[str] = []
    inicio = 0
    total = len(texto)
    while inicio < total:
        fim = min(inicio + tamanho_bloco, total)
        if fim < total:
            quebra = texto.rfind("\n", inicio, fim)
            if quebra > inicio + int(tamanho_bloco * 0.6):
                fim = quebra
        blocos.append(texto[inicio:fim].strip())
        inicio = fim
    return [b for b in blocos if b]


def absorver_edital_verticalizado(
    concurso_chave: str,
    titulo_edital: str,
    texto_edital: str,
    caminho_db: str = "memoria_estudos.db",
) -> Dict[str, Any]:
    inicializar_banco(caminho_db)
    client = obter_cliente()
    blocos = dividir_em_blocos(texto_edital, tamanho_bloco=18000)
    if not blocos:
        raise ValueError("O texto do edital está vazio.")

    disciplinas_acumuladas: Dict[str, Dict[str, List[str]]] = {}

    system_instruction = (
        "Você é um especialista em organização de editais de concursos públicos. "
        "Sua tarefa é absorver integralmente o trecho do edital fornecido e extrair os conteúdos programáticos "
        "de forma verticalizada (Disciplina -> Tópico -> Subtópicos/Itens cobrados). "
        "Não omita tópicos ou subtópicos presentes no trecho. Responda exclusivamente em JSON válido."
    )

    for i, bloco in enumerate(blocos, start=1):
        prompt = (
            f"Concurso / Busca: {concurso_chave}\n"
            f"Trecho {i} de {len(blocos)} do edital:\n\n{bloco}\n\n"
            "Retorne APENAS um JSON no formato:\n"
            '{"disciplinas": [{"nome": "Nome da Disciplina", "topicos": [{"titulo": "Tópico", "subtopicos": ["Item 1", "Item 2"]}]}]}'
        )
        raw_text = _executar_geracao(
            client=client,
            contents=prompt,
            system_instruction=system_instruction,
            usar_busca=False,
            json_output=True,
        )
        try:
            dados = json.loads(raw_text)
        except json.JSONDecodeError:
            dados = {
                "disciplinas": [
                    {
                        "nome": f"Conteúdo Extraído (Parte {i})",
                        "topicos": [{"titulo": "Itens do trecho", "subtopicos": [raw_text[:2500]]}],
                    }
                ]
            }

        for disc in dados.get("disciplinas", []):
            nome_disc = str(disc.get("nome", "Geral")).strip() or "Geral"
            disciplinas_acumuladas.setdefault(nome_disc, {})
            for top in disc.get("topicos", []):
                titulo_top = str(top.get("titulo", "Tópico geral")).strip() or "Tópico geral"
                sub_lista = disciplinas_acumuladas[nome_disc].setdefault(titulo_top, [])
                for sub in top.get("subtopicos", []):
                    sub_str = str(sub).strip()
                    if sub_str and sub_str not in sub_lista:
                        sub_lista.append(sub_str)

    estrutura_final: List[Dict[str, Any]] = []
    for nome_disc, topicos_dict in disciplinas_acumuladas.items():
        topicos_lista = [
            {"titulo": t_nome, "subtopicos": s_lista}
            for t_nome, s_lista in topicos_dict.items()
        ]
        estrutura_final.append({"nome": nome_disc, "topicos": topicos_lista})

    estrutura_json = json.dumps(estrutura_final, ensure_ascii=False)
    conn = sqlite3.connect(caminho_db)
    cur = conn.cursor()
    cur.execute("DELETE FROM edital_verticalizado WHERE concurso_chave = ?", (concurso_chave,))
    cur.execute(
        """
        INSERT INTO edital_verticalizado (concurso_chave, titulo_edital, estrutura_json, texto_completo)
        VALUES (?, ?, ?, ?)
        """,
        (concurso_chave, titulo_edital, estrutura_json, texto_edital),
    )
    conn.commit()
    conn.close()

    return {
        "concurso_chave": concurso_chave,
        "titulo_edital": titulo_edital,
        "blocos_processados": len(blocos),
        "disciplinas": estrutura_final,
    }


def obter_edital_salvo(
    concurso_chave: str,
    caminho_db: str = "memoria_estudos.db",
) -> Optional[Dict[str, Any]]:
    if not concurso_chave.strip():
        return None
    inicializar_banco(caminho_db)
    conn = sqlite3.connect(caminho_db)
    cur = conn.cursor()
    cur.execute(
        """
        SELECT titulo_edital, estrutura_json, texto_completo, atualizado_em
        FROM edital_verticalizado
        WHERE LOWER(concurso_chave) = LOWER(?)
        ORDER BY id DESC LIMIT 1
        """,
        (concurso_chave.strip(),),
    )
    row = cur.fetchone()
    conn.close()
    if not row:
        return None
    return {
        "titulo_edital": row[0],
        "disciplinas": json.loads(row[1]),
        "texto_completo": row[2],
        "atualizado_em": row[3],
    }


def _resumo_edital_para_contexto(edital: Optional[Dict[str, Any]], max_chars: int = 12000) -> str:
    if not edital:
        return "Nenhum edital verticalizado cadastrado ainda para esta busca."
    linhas: List[str] = [f"Edital absorvido: {edital['titulo_edital']}"]
    for disc in edital.get("disciplinas", []):
        linhas.append(f"\nDisciplina: {disc['nome']}")
        for top in disc.get("topicos", []):
            linhas.append(f"  - {top['titulo']}")
            for sub in top.get("subtopicos", []):
                linhas.append(f"    * {sub}")
    texto = "\n".join(linhas)
    return texto[:max_chars]


def buscar_e_retornar_por_nome(
    nome_digitado: str,
    foco_extra: str = "",
    contexto_pdf: str = "",
    caminho_db: str = "memoria_estudos.db",
) -> str:
    """Ensina com precisão o tema, conceito ou concurso informado, sem gerar simulado."""
    termo = nome_digitado.strip()
    if not termo:
        raise ValueError("Digite um assunto ou nome para estudar.")

    client = obter_cliente()
    edital = obter_edital_salvo(termo, caminho_db)
    edital_ctx = _resumo_edital_para_contexto(edital, max_chars=9000)

    system_instruction = (
        "Você é um professor de altíssima precisão técnica e didática. "
        "Seu único objetivo aqui é ENSINAR o assunto pedido com clareza, exatidão conceitual e rigor. "
        "NÃO crie simulados, NÃO coloque lista de questões e NÃO invente informações. "
        "Se algum detalhe específico não for certo ou depender de lei/edital/prova específica não informada, "
        "declare isso com transparência em vez de supor. "
        "Explique do fundamento ao detalhe essencial, com exemplos corretos e pontos de atenção."
    )

    partes = [f"Assunto / termo solicitado para ensino: {termo}"]
    if foco_extra.strip():
        partes.append(f"Ponto específico a ensinar: {foco_extra.strip()}")
    if edital:
        partes.append(f"Edital verticalizado salvo para referência:\n{edital_ctx}")
    if contexto_pdf.strip():
        partes.append(f"Material em PDF anexado:\n{contexto_pdf[:12000]}")

    partes.append(
        "Estruture a aula/explicação de forma limpa e precisa:\n"
        "1. Conceito central e definição exata\n"
        "2. Como funciona na prática (regras, elementos ou etapas essenciais)\n"
        "3. Exemplos claros e precisos\n"
        "4. Diferenças importantes, exceções e pontos de atenção (sem gerar questões ou simulado)"
    )

    resultado = _executar_geracao(
        client=client,
        contents="\n\n".join(partes),
        system_instruction=system_instruction,
        usar_busca=False,
    )
    registrar_historico("ensino_tema", termo, foco_extra.strip() or termo, resultado, caminho_db)
    return resultado


def responder_aula_focada(
    concurso_chave: str,
    assunto: str,
    estilo: str,
    contexto_pdf: str = "",
    caminho_db: str = "memoria_estudos.db",
) -> str:
    """Ensina estritamente o assunto ou dúvida pedida, com máxima precisão e sem simulados."""
    client = obter_cliente()
    ref_nome = concurso_chave.strip() or "Geral"
    edital = obter_edital_salvo(ref_nome, caminho_db)
    edital_ctx = _resumo_edital_para_contexto(edital)

    system_instruction = (
        "Você é um professor rigoroso, objetivo e tecnicamente preciso. "
        "REGRA ABSOLUTA: APENAS ENSINE o que foi pedido. "
        "Não crie simulados, não faça perguntas de prova no final, não divague para outros assuntos "
        "e não acrescente tópicos paralelos que não tenham sido solicitados. "
        "Seja exato nos conceitos e indique claramente quando algo exigir verificação em fonte oficial."
    )

    partes_prompt = [
        f"Contexto de estudo: {ref_nome}.",
        f"Estilo e profundidade de ensino: {estilo}.",
        f"Pedido exato (ensine SOMENTE isto com precisão):\n{assunto.strip()}",
    ]
    if edital:
        partes_prompt.append(f"Edital verticalizado absorvido:\n{edital_ctx}")
    if contexto_pdf.strip():
        partes_prompt.append(f"Material PDF de referência (use apenas o pertinente ao pedido):\n{contexto_pdf[:14000]}")

    resultado = _executar_geracao(
        client=client,
        contents="\n\n".join(partes_prompt),
        system_instruction=system_instruction,
        usar_busca=False,
    )
    registrar_historico("aula_focada", ref_nome, assunto.strip(), resultado, caminho_db)
    return resultado


def gerar_simulado_por_nome(
    nome_concurso_ou_prova: str,
    quantidade_questoes: int,
    disciplina_ou_foco: str = "",
    contexto_pdf: str = "",
    caminho_db: str = "memoria_estudos.db",
) -> str:
    """Gera simulado exclusivamente quando solicitado na aba de simulados."""
    termo = nome_concurso_ou_prova.strip()
    if not termo:
        raise ValueError("Digite o tema, concurso ou prova para gerar o simulado.")

    client = obter_cliente()
    edital = obter_edital_salvo(termo, caminho_db)
    edital_ctx = _resumo_edital_para_contexto(edital, max_chars=9000)

    system_
