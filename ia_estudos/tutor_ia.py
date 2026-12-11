def responder_aula_focada(
    concurso_chave: str,
    assunto: str,
    estilo: str,
    contexto_pdf: str = "",
    caminho_db: str = "memoria_estudos.db",
) -> str:
    client = obter_cliente()
    ref_info = PROVAS_REFERENCIA.get(
        concurso_chave,
        {"concurso": concurso_chave, "prova_ref": concurso_chave, "foco": ""},
    )
    edital = obter_edital_salvo(concurso_chave, caminho_db)
    edital_ctx = _resumo_edital_para_contexto(edital)

    system_instruction = (
        "Você é um professor rigoroso de preparação para concursos. "
        "REGRA ABSOLUTA: Responda APENAS ao que foi pedido pelo aluno. "
        "Não faça introduções genéricas, não divague para outros assuntos não solicitados, "
        "não adicione resumos extras fora do pedido e não acrescente tópicos laterais que não foram perguntados. "
        "Se houver edital verticalizado absorvido ou PDF anexado, alinhe o conteúdo estritamente ao que foi solicitado e às exigências do concurso."
    )

    partes_prompt = [
        f"Concurso alvo: {ref_info['concurso']} (Referência: {ref_info['prova_ref']}).",
        f"Estilo/profundidade solicitado: {estilo}.",
        f"Pedido exato do aluno (responda SOMENTE a isto):\n{assunto.strip()}",
    ]
    if edital:
        partes_prompt.append(f"Conteúdos do edital verticalizado absorvido:\n{edital_ctx}")
    if contexto_pdf.strip():
        partes_prompt.append(f"Material PDF de referência (use apenas o pertinente ao pedido):\n{contexto_pdf[:14000]}")

    resp = client.models.generate_content(
        model=MODELO_PADRAO,
        contents="\n\n".join(partes_prompt),
        config=types.GenerateContentConfig(
            system_instruction=system_instruction,
            temperature=0.2,
        ),
    )
    resultado = (resp.text or "").strip()
    registrar_historico("aula_focada", concurso_chave, assunto.strip(), resultado, caminho_db)
    return resultado
