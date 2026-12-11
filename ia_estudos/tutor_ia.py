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
    json_output: bool = False,
) -> str:
    config_kwargs: Dict[str, Any] = {
        "system_instruction": system_instruction,
    }
    if json_output:
        config_kwargs["response_mime_type"] = "application/json"

    try:
        resp = client.models.generate_content(
            model=MODELO_PADRAO,
            contents=contents,
            config=types.GenerateContentConfig(**config_kwargs),
        )
        return (resp.text or "").strip()
    except Exception as exc:
        msg = str(exc)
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
        "Extraia os conteúdos programáticos de forma verticalizada (Disciplina -> Tópico -> Subtópicos). "
        "Responda exclusivamente em JSON válido."
    )

    for i, bloco in enumerate(blocos, start=1):
        prompt = (
            f"Concurso / Referência: {concurso_chave}\n"
            f"Trecho {i} de {len(blocos)} do edital:\n\n{bloco}\n\n"
            "Retorne APENAS um JSON no formato:\n"
            '{"disciplinas": [{"nome": "Nome da Disciplina", "topicos": [{"titulo": "Tópico", "subtopicos": ["Item 1", "Item 2"]}]}]}'
        )
        raw_text = _executar_geracao(
            client=client,
            contents=prompt,
            system_instruction=system_instruction,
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


def _resumo_edital_para_contexto(edital: Optional[Dict[str, Any]], max_chars: int = 10000) -> str:
    if not edital:
        return "Nenhum edital verticalizado cadastrado para esta referência."
    linhas: List[str] = [f"Edital absorvido: {edital['titulo_edital']}"]
    for disc in edital.get("disciplinas", []):
        linhas.append(f"\nDisciplina: {disc['nome']}")
        for top in disc.get("topicos", []):
            linhas.append(f"  - {top['titulo']}")
            for sub in top.get("subtopicos", []):
                linhas.append(f"    * {sub}")
    return "\n".join(linhas)[:max_chars]


def _limpar_json_bruto(texto: str) -> str:
    limpo = texto.strip()
    if limpo.startswith("```"):
        linhas = limpo.splitlines()
        if linhas and linhas[0].startswith("```"):
            linhas = linhas[1:]
        if linhas and linhas[-1].strip() == "```":
            linhas = linhas[:-1]
        limpo = "\n".join(linhas).strip()
    return limpo


def _gerar_lote_questoes(
    client: genai.Client,
    termo: str,
    foco_texto: str,
    estilo_prova: str,
    inicio_num: int,
    qtd_lote: int,
    edital_ctx: str,
    contexto_pdf: str,
) -> List[Dict[str, Any]]:
    system_instruction = (
        "Você é uma banca examinadora rigorosa e tecnicamente precisa. "
        "Elabore questões inéditas, claras, sem ambiguidade e fiéis à legislação/doutrina vigente. "
        "Responda EXCLUSIVAMENTE em JSON válido."
    )

    if "Certo / Errado" in estilo_prova:
        regra_alternativas = (
            'Cada questão deve ter exatamente 2 alternativas: ["Certo", "Errado"], '
            'e o campo "gabarito" deve ser exatamente "Certo" ou "Errado".'
        )
    else:
        regra_alternativas = (
            'Cada questão deve ter exatamente 5 alternativas no formato '
            '["A) ...", "B) ...", "C) ...", "D) ...", "E) ..."], '
            'e o campo "gabarito" deve ser apenas a letra correta: "A", "B", "C", "D" ou "E".'
        )

    partes = [
        f"Tema / Concurso / Prova: {termo}",
        f"Disciplina / Foco: {foco_texto}",
        f"Formato das questões: {estilo_prova}",
        f"Gere exatamente {qtd_lote} questões, numeradas sequencialmente a partir do número {inicio_num} até {inicio_num + qtd_lote - 1}.",
        regra_alternativas,
        f"Edital de referência:\n{edital_ctx}",
    ]
    if contexto_pdf.strip():
        partes.append(f"Material PDF de apoio:\n{contexto_pdf[:10000]}")

    partes.append(
        "Retorne APENAS um JSON válido com esta estrutura exata:\n"
        '{"questoes": [{"numero": 1, "topico": "Subtema específico da questão", '
        '"enunciado": "Texto completo da questão", '
        '"alternativas": ["A) ...", "B) ...", "C) ...", "D) ...", "E) ..."], '
        '"gabarito": "A", '
        '"explicacao_curta": "Fundamento objetivo da resposta correta"}]}'
    )

    raw = _executar_geracao(
        client=client,
        contents="\n\n".join(partes),
        system_instruction=system_instruction,
        json_output=True,
    )
    dados = json.loads(_limpar_json_bruto(raw))
    questoes_brutas = dados.get("questoes", [])

    questoes_validas: List[Dict[str, Any]] = []
    for idx, q in enumerate(questoes_brutas):
        num = inicio_num + idx
        alternativas = [str(a).strip() for a in q.get("alternativas", []) if str(a).strip()]
        gabarito = str(q.get("gabarito", "")).strip()
        if "Certo / Errado" in estilo_prova:
            if not alternativas:
                alternativas = ["Certo", "Errado"]
            gabarito = "Certo" if gabarito.lower().startswith("c") else "Errado"
        else:
            if gabarito:
                gabarito = gabarito[0].upper()

        questoes_validas.append(
            {
                "numero": num,
                "topico": str(q.get("topico", foco_texto)).strip() or foco_texto,
                "enunciado": str(q.get("enunciado", "")).strip(),
                "alternativas": alternativas,
                "gabarito": gabarito,
                "explicacao_curta": str(q.get("explicacao_curta", "")).strip(),
            }
        )
    return questoes_validas


def gerar_simulado_estruturado(
    nome_concurso_ou_prova: str,
    quantidade_questoes: int,
    estilo_prova: str = "Múltipla Escolha (A, B, C, D, E)",
    disciplina_ou_foco: str = "",
    contexto_pdf: str = "",
    caminho_db: str = "memoria_estudos.db",
) -> List[Dict[str, Any]]:
    """Gera entre 1 e 60 questões estruturadas para resolução e correção posterior."""
    termo = nome_concurso_ou_prova.strip()
    if not termo:
        raise ValueError("Digite o assunto, disciplina ou concurso para gerar o simulado.")

    qtd = max(1, min(60, int(quantidade_questoes)))
    client = obter_cliente()
    edital = obter_edital_salvo(termo, caminho_db)
    edital_ctx = _resumo_edital_para_contexto(edital, max_chars=8000)
    foco_texto = disciplina_ou_foco.strip() or f"Conteúdos principais de {termo}"

    # Divide em lotes de até 20 questões para manter alta qualidade e evitar corte de JSON até 60 questões
    tamanho_lote = 20
    todas_questoes: List[Dict[str, Any]] = []
    numero_atual = 1

    while len(todas_questoes) < qtd:
        faltam = qtd - len(todas_questoes)
        qtd_este_lote = min(tamanho_lote, faltam)
        lote = _gerar_lote_questoes(
            client=client,
            termo=termo,
            foco_texto=foco_texto,
            estilo_prova=estilo_prova,
            inicio_num=numero_atual,
            qtd_lote=qtd_este_lote,
            edital_ctx=edital_ctx,
            contexto_pdf=contexto_pdf,
        )
        if not lote:
            break
        todas_questoes.extend(lote)
        numero_atual = len(todas_questoes) + 1

    todas_questoes = todas_questoes[:qtd]
    resumo_registro = "\n".join(
        [f"Q{q['numero']} [{q['topico']}]: {q['enunciado']} (Gab: {q['gabarito']})" for q in todas_questoes]
    )
    registrar_historico(
        "simulado_estruturado",
        termo,
        f"{len(todas_questoes)} questões | {estilo_prova} | {foco_texto}",
        resumo_registro,
        caminho_db,
    )
    return todas_questoes


def gerar_aula_sobre_erros(
    tema_simulado: str,
    questoes_erradas: List[Dict[str, Any]],
    contexto_pdf: str = "",
    caminho_db: str = "memoria_estudos.db",
) -> str:
    """Após corrigir o simulado, dá uma aula precisa focada exclusivamente nos erros do aluno."""
    if not questoes_erradas:
        return "Você não errou nenhuma questão neste simulado. Nenhuma aula de correção necessária!"

    client = obter_cliente()
    edital = obter_edital_salvo(tema_simulado, caminho_db)
    edital_ctx = _resumo_edital_para_contexto(edital, max_chars=7000)

    system_instruction = (
        "Você é um professor de altíssima precisão técnica e didática. "
        "O aluno acabou de fazer um simulado e errou questões específicas. "
        "Sua tarefa é dar uma AULA COMPLETA E PRECISA focada EXCLUSIVAMENTE nos assuntos e erros cometidos. "
        "NÃO crie novas questões, NÃO gere novo simulado e NÃO divague para assuntos que o aluno acertou. "
        "Para cada erro: (1) explique o conceito/regra exata com rigor técnico, "
        "(2) mostre exatamente por que a alternativa marcada pelo aluno está errada e por que o gabarito é o correto, "
        "e (3) destaque a pegadinha para ele nunca mais errar."
    )

    blocos_erros: List[str] = []
    for item in questoes_erradas:
        q = item["questao"]
        resp_usuario = item["resposta_usuario"] or "Deixada em branco"
        alternativas_txt = "\n".join(q.get("alternativas", []))
        blocos_erros.append(
            f"### Questão {q['numero']} — Tópico: {q['topico']}\n"
            f"Enunciado: {q['enunciado']}\n"
            f"Alternativas:\n{alternativas_txt}\n"
            f"Resposta marcada pelo aluno: {resp_usuario}\n"
            f"Gabarito oficial: {q['gabarito']}\n"
            f"Base do gabarito: {q.get('explicacao_curta', '')}"
        )

    partes = [
        f"Tema do simulado: {tema_simulado}",
        f"Total de questões erradas/não pontuadas: {len(questoes_erradas)}",
        "Questões que o aluno errou:\n\n" + "\n\n---\n\n".join(blocos_erros),
        f"Referência de edital:\n{edital_ctx}",
    ]
    if contexto_pdf.strip():
        partes.append(f"Material PDF de referência:\n{contexto_pdf[:10000]}")

    partes.append(
        "Entregue agora a aula organizada por tópico/questão errada, com clareza absoluta, "
        "precisão conceitual e sem gerar novas questões."
    )

    aula = _executar_geracao(
        client=client,
        contents="\n\n".join(partes),
        system_instruction=system_instruction,
    )
    registrar_historico(
        "aula_pos_erros",
        tema_simulado,
        f"Aula sobre {len(questoes_erradas)} erro(s)",
        aula,
        caminho_db,
    )
    return aula
