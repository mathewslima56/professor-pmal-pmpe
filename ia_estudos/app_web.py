import streamlit as st

from tutor_ia import (
    absorver_edital_verticalizado,
    buscar_e_retornar_por_nome,
    extrair_texto_pdf,
    gerar_simulado_por_nome,
    inicializar_banco,
    obter_chave_api,
    obter_edital_salvo,
    responder_aula_focada,
)


st.set_page_config(
    page_title="Professor de Ensino Preciso",
    layout="wide",
)

inicializar_banco()

if "texto_pdf" not in st.session_state:
    st.session_state.texto_pdf = ""
if "nome_pdf" not in st.session_state:
    st.session_state.nome_pdf = ""
if "tema_ativo" not in st.session_state:
    st.session_state.tema_ativo = "Direito Penal Militar"

st.title("Professor — Ensino Preciso")

if not obter_chave_api():
    st.warning(
        "Chave da API Gemini não configurada. Configure a variável de ambiente `GEMINI_API_KEY` "
        "no painel do Render (aba Environment) e aguarde o deploy."
    )

with st.sidebar:
    st.header("Tema / Referência")
    tema_global = st.text_input(
        "Assunto, disciplina ou referência",
        value=st.session_state.tema_ativo,
        placeholder="Ex.: Direito Penal Militar, Crase, Atos Administrativos...",
    )
    st.session_state.tema_ativo = tema_global

    st.subheader("Seu PDF")
    pdf_upload = st.file_uploader("Upload", type=["pdf"], help="Material de apoio para o ensino.")
    if pdf_upload is not None:
        if pdf_upload.name != st.session_state.nome_pdf:
            st.session_state.texto_pdf = extrair_texto_pdf(pdf_upload.getvalue())
            st.session_state.nome_pdf = pdf_upload.name
        st.success(f"PDF ativo: {st.session_state.nome_pdf}")
    else:
        st.info("Nenhum PDF ativo.")

    edital_ativo = obter_edital_salvo(st.session_state.tema_ativo)
    total_disciplinas = len(edital_ativo["disciplinas"]) if edital_ativo else 0

    col_m1, col_m2 = st.columns(2)
    col_m1.metric("Tema atual", st.session_state.tema_ativo or "—")
    col_m2.metric("Disciplinas", total_disciplinas)

aba_ensino, aba_aula, aba_simulados, aba_edital = st.tabs(
    [
        "Ensinar Assunto",
        "Aula Focada",
        "Simulados",
        "Edital Verticalizado",
    ]
)

with aba_ensino:
    st.subheader("Ensino completo e preciso do assunto")
    assunto_ensino = st.text_input(
        "Digite o assunto ou tema para a IA ensinar",
        value=st.session_state.tema_ativo,
        key="input_assunto_ensino",
        placeholder="Ex.: Crime militar próprio e impróprio, Crase, Competência administrativa...",
    )
    detalhe_ensino = st.text_input(
        "Ponto específico que você quer que a IA explique com precisão (opcional)",
        placeholder="Ex.: critérios de classificação, exceções ou diferenças essenciais",
    )

    if st.button("Ensinar com precisão", type="primary"):
        st.session_state.tema_ativo = assunto_ensino
        if not assunto_ensino.strip():
            st.error("Digite um assunto para a IA ensinar.")
        else:
            with st.spinner(f"Preparando explicação precisa sobre '{assunto_ensino.strip()}'..."):
                try:
                    explicacao = buscar_e_retornar_por_nome(
                        nome_digitado=assunto_ensino,
                        foco_extra=detalhe_ensino,
                        contexto_pdf=st.session_state.texto_pdf,
                    )
                    st.markdown(explicacao)
                except Exception as exc:
                    st.error(f"Erro ao ensinar: {exc}")

with aba_aula:
    st.subheader("1. O que você quer aprender?")
    contexto_aula = st.text_input(
        "Referência / contexto (opcional)",
        value=st.session_state.tema_ativo,
        placeholder="Ex.: Direito Administrativo ou deixe em branco",
    )
    assunto = st.text_area(
        "Assunto, conceito ou dúvida (a IA vai APENAS ensinar o que você pedir)",
        height=120,
        placeholder="Ex.: Explique apenas os requisitos do ato administrativo de forma objetiva e exata.",
    )
    estilo = st.selectbox(
        "Estilo de ensino",
        options=[
            "Ensino direto, exato e focado estritamente no pedido",
            "Ensino detalhado do fundamento à aplicação, com exemplos e exceções exatas",
            "Resumo conceitual preciso para revisão",
        ],
    )

    if st.button("Gerar aula focada", type="primary"):
        if not assunto.strip():
            st.error("Digite o assunto ou a dúvida que você quer aprender.")
        else:
            with st.spinner("Ensinando o conteúdo solicitado..."):
                try:
                    resposta = responder_aula_focada(
                        concurso_chave=contexto_aula,
                        assunto=assunto,
                        estilo=estilo,
                        contexto_pdf=st.session_state.texto_pdf,
                    )
                    st.markdown(resposta)
                except Exception as exc:
                    st.error(f"Erro ao gerar aula: {exc}")

with aba_simulados:
    st.subheader("Simulados (somente quando você pedir aqui)")
    nome_simulado = st.text_input(
        "Assunto, disciplina ou prova do simulado",
        value=st.session_state.tema_ativo,
        placeholder="Ex.: Direito Penal Militar, Direito Constitucional...",
    )

    col_s1, col_s2 = st.columns([1, 2])
    with col_s1:
        qtd_questoes = st.slider("Quantidade de questões", min_value=3, max_value=20, value=5)
    with col_s2:
        foco_simulado = st.text_input(
            "Subtema específico (opcional)",
            placeholder="Ex.: Crimes contra a administração militar ou deixe em branco",
        )

    if st.button("Gerar simulado", type="primary"):
        st.session_state.tema_ativo = nome_simulado
        if not nome_simulado.strip():
            st.error("Digite o assunto ou prova para gerar o simulado.")
        else:
            with st.spinner("Montando simulado..."):
                try:
                    simulado_texto = gerar_simulado_por_nome(
                        nome_concurso_ou_prova=nome_simulado,
                        quantidade_questoes=qtd_questoes,
                        disciplina_ou_foco=foco_simulado,
                        contexto_pdf=st.session_state.texto_pdf,
                    )
                    st.markdown(simulado_texto)
                except Exception as exc:
                    st.error(f"Erro ao criar simulado: {exc}")

with aba_edital:
    nome_edital_ref = st.text_input(
        "Nome do edital / programa verticalizado",
        value=st.session_state.tema_ativo,
        placeholder="Ex.: Programa de Estudos, Edital...",
    )
    st.subheader(f"Conteúdo Verticalizado — {nome_edital_ref or 'Geral'}")
    st.write(
        "Envie o PDF ou cole o texto do conteúdo programático para organizar as disciplinas e tópicos."
    )

    titulo_edital = st.text_input(
        "Título / identificação",
        value=f"Programa {nome_edital_ref}".strip(),
    )
    edital_pdf = st.file_uploader("Enviar PDF", type=["pdf"], key="upload_edital_pdf")
    texto_colado = st.text_area(
        "Ou cole o texto aqui",
        height=180,
        placeholder="Cole aqui o conteúdo programático...",
    )

    if st.button("Absorver conteúdo verticalizado", type="primary"):
        chave_edital = nome_edital_ref.strip() or "Geral"
        st.session_state.tema_ativo = chave_edital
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
            st.error("Envie um PDF ou cole o texto antes de absorver.")
        else:
            with st.spinner("Organizando os conteúdos verticalizados..."):
                try:
                    resultado_edital = absorver_edital_verticalizado(
                        concurso_chave=chave_edital,
                        titulo_edital=titulo_edital.strip() or f"Programa {chave_edital}",
                        texto_edital=texto_final_edital,
                    )
                    st.success(
                        f"Conteúdo absorvido ({resultado_edital['blocos_processados']} bloco(s) processado(s))."
                    )
                    st.rerun()
                except Exception as exc:
                    st.error(f"Erro ao absorver conteúdo: {exc}")

    st.divider()
    edital_salvo = obter_edital_salvo(nome_edital_ref)
    if not edital_salvo:
        st.info("Nenhum conteúdo verticalizado salvo para esse tema ainda.")
    else:
        st.markdown(f"### Conteúdos — {edital_salvo['titulo_edital']}")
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
                        st.markdown("- Conteúdo conforme o programa")
