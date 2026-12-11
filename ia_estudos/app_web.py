import streamlit as st

from tutor_ia import (
    PROVAS_REFERENCIA,
    absorver_edital_verticalizado,
    extrair_texto_pdf,
    gerar_simulado_ultima_prova,
    inicializar_banco,
    obter_chave_api,
    obter_edital_salvo,
    responder_aula_focada,
)


st.set_page_config(
    page_title="Professor & Simulados — Aprovação Sólida",
    layout="wide",
)

inicializar_banco()

if "texto_pdf" not in st.session_state:
    st.session_state.texto_pdf = ""
if "nome_pdf" not in st.session_state:
    st.session_state.nome_pdf = ""

st.title("Professor & Simulados — Aprovação Sólida")

if not obter_chave_api():
    st.warning(
        "Chave da API Gemini não configurada. Configure a variável de ambiente `GEMINI_API_KEY` "
        "no painel do seu servidor/hospedagem e reinicie o app."
    )

with st.sidebar:
    st.header("Painel do Aluno")
    opcoes_concurso = list(PROVAS_REFERENCIA.keys())
    concurso_selecionado = st.radio(
        "Concurso / Última Prova de Referência",
        options=opcoes_concurso,
        index=0,
    )

    st.subheader("Seu PDF")
    pdf_upload = st.file_uploader("Upload", type=["pdf"], help="Base complementar para aulas e simulados.")
    if pdf_upload is not None:
        if pdf_upload.name != st.session_state.nome_pdf:
            st.session_state.texto_pdf = extrair_texto_pdf(pdf_upload.getvalue())
            st.session_state.nome_pdf = pdf_upload.name
        st.success(f"PDF ativo: {st.session_state.nome_pdf}")
    else:
        st.info("Nenhum PDF ativo.")

    edital_ativo = obter_edital_salvo(concurso_selecionado)
    total_disciplinas = len(edital_ativo["disciplinas"]) if edital_ativo else 0

    col_m1, col_m2 = st.columns(2)
    col_m1.metric("Concurso", concurso_selecionado)
    col_m2.metric("Disciplinas no Edital", total_disciplinas)

aba_aula, aba_simulados, aba_edital = st.tabs(
    [
        "Professor (aula e dúvidas)",
        "Simulados (última prova)",
        "Edital Verticalizado",
    ]
)

with aba_aula:
    st.subheader("1. O que você quer aprender?")
    assunto = st.text_area(
        "Assunto, conceito ou dúvida (a IA responderá APENAS ao que você pedir)",
        height=120,
        placeholder="Ex.: Explique apenas os requisitos do ato administrativo segundo o edital, sem assuntos paralelos.",
    )
    estilo = st.selectbox(
        "Profundidade e estilo da aula",
        options=[
            "Direto ao ponto, objetivo e focado estritamente no pedido",
            "Explicação aprofundada do zero: lógica, exemplos, exceções e pegadinhas (apenas no tema pedido)",
            "Esquema de revisão focado no tema pedido",
        ],
    )

    if st.button("Gerar aula focada", type="primary"):
        if not assunto.strip():
            st.error("Digite o assunto ou a dúvida que você quer estudar.")
        else:
            with st.spinner("Gerando resposta focada no seu pedido..."):
                try:
                    resposta = responder_aula_focada(
                        concurso_chave=concurso_selecionado,
                        assunto=assunto,
                        estilo=estilo,
                        contexto_pdf=st.session_state.texto_pdf,
                    )
                    st.markdown(resposta)
                except Exception as exc:
                    st.error(f"Erro ao gerar aula: {exc}")

with aba_simulados:
    st.subheader("Simulado baseado na última prova do concurso")
    prova_escolhida = st.selectbox(
        "Escolha o concurso e a última prova de referência",
        options=list(PROVAS_REFERENCIA.keys()),
        index=list(PROVAS_REFERENCIA.keys()).index(concurso_selecionado)
        if concurso_selecionado in PROVAS_REFERENCIA
        else 0,
    )
    info_prova = PROVAS_REFERENCIA[prova_escolhida]
    st.caption(
        f"Referência selecionada: **{info_prova['prova_ref']}** ({info_prova['banca']}) — {info_prova['foco']}"
    )

    col_s1, col_s2 = st.columns([1, 2])
    with col_s1:
        qtd_questoes = st.slider("Quantidade de questões", min_value=3, max_value=20, value=5)
    with col_s2:
        foco_simulado = st.text_input(
            "Disciplina ou assunto específico (opcional)",
            placeholder="Ex.: Direito Constitucional, Português, Raciocínio Lógico ou deixe em branco para o geral",
        )

    if st.button("Criar simulado baseado na última prova", type="primary"):
        with st.spinner(f"Buscando padrão de {info_prova['prova_ref']} e montando simulado..."):
            try:
                simulado_texto = gerar_simulado_ultima_prova(
                    prova_chave=prova_escolhida,
                    quantidade_questoes=qtd_questoes,
                    disciplina_ou_foco=foco_simulado,
                    contexto_pdf=st.session_state.texto_pdf,
                )
                st.markdown(simulado_texto)
            except Exception as exc:
                st.error(f"Erro ao criar simulado: {exc}")

with aba_edital:
    st.subheader(f"Edital Verticalizado — {concurso_selecionado}")
    st.write(
        "Envie o PDF do edital ou cole o texto completo do edital para a IA absorver todos os conteúdos "
        "e montar a estrutura verticalizada dos assuntos cobrados."
    )

    titulo_edital = st.text_input(
        "Título / identificação do edital",
        value=f"Edital {concurso_selecionado}",
    )
    edital_pdf = st.file_uploader("Enviar PDF do edital", type=["pdf"], key="upload_edital_pdf")
    texto_colado = st.text_area(
        "Ou cole o texto do edital aqui",
        height=180,
        placeholder="Cole aqui o conteúdo programático ou o texto completo do edital...",
    )

    if st.button("Baixar / Absorver todo o edital verticalizado", type="primary"):
        texto_final_edital = ""
        if edital_pdf is not None:
            texto_final_edital = extrair_texto_pdf(edital_pdf.getvalue())
        if texto_colado.strip():
            texto_final_edital = (
                f"{texto_final_edital}\n\n{texto_colado.strip()}".strip()
                if texto_final_edital
                else texto_colado.strip()
            )

        if not texto_final_edital.strip():
            st.error("Envie um PDF do edital ou cole o texto do edital antes de absorver.")
        else:
            with st.spinner("Lendo o edital inteiro e organizando os assuntos cobrados..."):
                try:
                    resultado_edital = absorver_edital_verticalizado(
                        concurso_chave=concurso_selecionado,
                        titulo_edital=titulo_edital.strip() or f"Edital {concurso_selecionado}",
                        texto_edital=texto_final_edital,
                    )
                    st.success(
                        f"Edital absorvido com sucesso ({resultado_edital['blocos_processados']} bloco(s) processado(s))."
                    )
                    st.rerun()
                except Exception as exc:
                    st.error(f"Erro ao absorver o edital: {exc}")

    st.divider()
    edital_salvo = obter_edital_salvo(concurso_selecionado)
    if not edital_salvo:
        st.info("Nenhum edital verticalizado foi absorvido para este concurso ainda.")
    else:
        st.markdown(f"### Assuntos Cobrados — {edital_salvo['titulo_edital']}")
        st.caption(f"Última atualização: {edital_salvo['atualizado_em']}")
        for disc in edital_salvo.get("disciplinas", []):
            with st.expander(f"Disciplina: {disc['nome']}", expanded=True):
                for top in disc.get("topicos", []):
                    st.markdown(f"**{top['titulo']}**")
                    subtopicos = top.get("subtopicos", [])
                    if subtopicos:
                        for sub in subtopicos:
                            st.markdown(f"- {sub}")
                    else:
                        st.markdown("- Conteúdo cobrado conforme o edital")
