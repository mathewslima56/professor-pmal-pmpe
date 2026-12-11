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
    page_title="Professor & Busca — Aprovação Sólida",
    layout="wide",
)

inicializar_banco()

if "texto_pdf" not in st.session_state:
    st.session_state.texto_pdf = ""
if "nome_pdf" not in st.session_state:
    st.session_state.nome_pdf = ""
if "nome_pesquisa" not in st.session_state:
    st.session_state.nome_pesquisa = "PMPE 2024"

st.title("Professor & Simulados — Busca por Nome")

if not obter_chave_api():
    st.warning(
        "Chave da API Gemini não configurada. Configure a variável de ambiente `GEMINI_API_KEY` "
        "no painel do seu servidor/hospedagem e reinicie o app."
    )

with st.sidebar:
    st.header("Painel de Busca")
    nome_global = st.text_input(
        "Digite o nome do concurso, prova ou tema",
        value=st.session_state.nome_pesquisa,
        placeholder="Ex.: PMPE 2024, PF 2023, PRF, Direito Penal...",
    )
    st.session_state.nome_pesquisa = nome_global

    st.subheader("Seu PDF")
    pdf_upload = st.file_uploader("Upload", type=["pdf"], help="Base complementar para busca, aulas e simulados.")
    if pdf_upload is not None:
        if pdf_upload.name != st.session_state.nome_pdf:
            st.session_state.texto_pdf = extrair_texto_pdf(pdf_upload.getvalue())
            st.session_state.nome_pdf = pdf_upload.name
        st.success(f"PDF ativo: {st.session_state.nome_pdf}")
    else:
        st.info("Nenhum PDF ativo.")

    edital_ativo = obter_edital_salvo(st.session_state.nome_pesquisa)
    total_disciplinas = len(edital_ativo["disciplinas"]) if edital_ativo else 0

    col_m1, col_m2 = st.columns(2)
    col_m1.metric("Busca atual", st.session_state.nome_pesquisa or "—")
    col_m2.metric("Disciplinas no Edital", total_disciplinas)

aba_busca, aba_aula, aba_simulados, aba_edital = st.tabs(
    [
        "Buscar por Nome",
        "Professor (aula focada)",
        "Simulados (última prova)",
        "Edital Verticalizado",
    ]
)

with aba_busca:
    st.subheader("Digite o nome para a IA buscar e trazer um retorno completo")
    nome_busca = st.text_input(
        "Nome para buscar",
        value=st.session_state.nome_pesquisa,
        key="input_nome_busca",
        placeholder="Digite o nome exato do concurso, última prova ou assunto...",
    )
    foco_busca = st.text_input(
        "O que você quer destacar no retorno? (opcional)",
        placeholder="Ex.: última prova, banca, disciplinas, pontos críticos ou resumo completo",
    )

    if st.button("Buscar e gerar retorno", type="primary"):
        st.session_state.nome_pesquisa = nome_busca
        if not nome_busca.strip():
            st.error("Digite um nome antes de buscar.")
        else:
            with st.spinner(f"Buscando informações sobre '{nome_busca.strip()}'..."):
                try:
                    retorno = buscar_e_retornar_por_nome(
                        nome_digitado=nome_busca,
                        foco_extra=foco_busca,
                        contexto_pdf=st.session_state.texto_pdf,
                    )
                    st.markdown(retorno)
                except Exception as exc:
                    st.error(f"Erro na busca: {exc}")

with aba_aula:
    st.subheader("1. O que você quer aprender?")
    contexto_aula = st.text_input(
        "Concurso / prova / referência (opcional)",
        value=st.session_state.nome_pesquisa,
        placeholder="Ex.: PMPE 2024 ou deixe o tema direto abaixo",
    )
    assunto = st.text_area(
        "Assunto, conceito ou dúvida (a IA responderá APENAS ao que você pedir)",
        height=120,
        placeholder="Ex.: Explique apenas os requisitos do ato administrativo, sem assuntos paralelos.",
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
                        concurso_chave=contexto_aula,
                        assunto=assunto,
                        estilo=estilo,
                        contexto_pdf=st.session_state.texto_pdf,
                    )
                    st.markdown(resposta)
                except Exception as exc:
                    st.error(f"Erro ao gerar aula: {exc}")

with aba_simulados:
    st.subheader("Simulado baseado na última prova do nome digitado")
    nome_prova = st.text_input(
        "Digite o nome do concurso ou prova",
        value=st.session_state.nome_pesquisa,
        placeholder="Ex.: PMPE 2024, PF 2023, PMAL, PC...",
    )

    col_s1, col_s2 = st.columns([1, 2])
    with col_s1:
        qtd_questoes = st.slider("Quantidade de questões", min_value=3, max_value=20, value=5)
    with col_s2:
        foco_simulado = st.text_input(
            "Disciplina ou assunto específico (opcional)",
            placeholder="Ex.: Direito Constitucional, Português, Raciocínio Lógico ou deixe em branco",
        )

    if st.button("Buscar última prova e criar simulado", type="primary"):
        st.session_state.nome_pesquisa = nome_prova
        if not nome_prova.strip():
            st.error("Digite o nome do concurso ou da prova.")
        else:
            with st.spinner(f"Buscando a última prova de '{nome_prova.strip()}' e montando simulado..."):
                try:
                    simulado_texto = gerar_simulado_por_nome(
                        nome_concurso_ou_prova=nome_prova,
                        quantidade_questoes=qtd_questoes,
                        disciplina_ou_foco=foco_simulado,
                        contexto_pdf=st.session_state.texto_pdf,
                    )
                    st.markdown(simulado_texto)
                except Exception as exc:
                    st.error(f"Erro ao criar simulado: {exc}")

with aba_edital:
    nome_edital_ref = st.text_input(
        "Nome do concurso / edital verticalizado",
        value=st.session_state.nome_pesquisa,
        placeholder="Ex.: PMPE 2024, PF 2023...",
    )
    st.subheader(f"Edital Verticalizado — {nome_edital_ref or 'Geral'}")
    st.write(
        "Envie o PDF do edital ou cole o texto completo do edital para a IA absorver todos os conteúdos "
        "e montar a estrutura verticalizada dos assuntos cobrados."
    )

    titulo_edital = st.text_input(
        "Título / identificação do edital",
        value=f"Edital {nome_edital_ref}".strip(),
    )
    edital_pdf = st.file_uploader("Enviar PDF do edital", type=["pdf"], key="upload_edital_pdf")
    texto_colado = st.text_area(
        "Ou cole o texto do edital aqui",
        height=180,
        placeholder="Cole aqui o conteúdo programático ou o texto completo do edital...",
    )

    if st.button("Baixar / Absorver todo o edital verticalizado", type="primary"):
        chave_edital = nome_edital_ref.strip() or "Edital Geral"
        st.session_state.nome_pesquisa = chave_edital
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
                        concurso_chave=chave_edital,
                        titulo_edital=titulo_edital.strip() or f"Edital {chave_edital}",
                        texto_edital=texto_final_edital,
                    )
                    st.success(
                        f"Edital absorvido com sucesso ({resultado_edital['blocos_processados']} bloco(s) processado(s))."
                    )
                    st.rerun()
                except Exception as exc:
                    st.error(f"Erro ao absorver o edital: {exc}")

    st.divider()
    edital_salvo = obter_edital_salvo(nome_edital_ref)
    if not edital_salvo:
        st.info("Nenhum edital verticalizado foi absorvido para esse nome ainda.")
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
