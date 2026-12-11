import streamlit as st

from tutor_ia import (
    absorver_edital_verticalizado,
    extrair_texto_pdf,
    gerar_aula_sobre_erros,
    gerar_simulado_estruturado,
    inicializar_banco,
    obter_chave_api,
    obter_edital_salvo,
)


st.set_page_config(
    page_title="IA do Mathews — Simulados e Aula nos Erros",
    layout="wide",
)

inicializar_banco()

if "texto_pdf" not in st.session_state:
    st.session_state.texto_pdf = ""
if "nome_pdf" not in st.session_state:
    st.session_state.nome_pdf = ""
if "tema_ativo" not in st.session_state:
    st.session_state.tema_ativo = "Direito Penal Militar"
if "questoes_simulado" not in st.session_state:
    st.session_state.questoes_simulado = []
if "simulado_corrigido" not in st.session_state:
    st.session_state.simulado_corrigido = False
if "resultado_correcao" not in st.session_state:
    st.session_state.resultado_correcao = None
if "aula_erros_texto" not in st.session_state:
    st.session_state.aula_erros_texto = ""

st.title("IA do Mathews — Simulados (até 60 questões) + Aula sobre os Erros")

if not obter_chave_api():
    st.warning(
        "Chave da API Gemini não configurada. Configure a variável `GEMINI_API_KEY` "
        "no painel do Render (aba Environment) e aguarde o deploy."
    )

with st.sidebar:
    st.header("Configuração de Estudo")
    tema_global = st.text_input(
        "Tema, disciplina ou concurso",
        value=st.session_state.tema_ativo,
        placeholder="Ex.: PMAL, Direito Penal Militar, Português...",
    )
    st.session_state.tema_ativo = tema_global

    st.subheader("PDF de Apoio (Opcional)")
    pdf_upload = st.file_uploader("Enviar PDF", type=["pdf"])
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
    col_m1.metric("Tema", st.session_state.tema_ativo or "—")
    col_m2.metric("Disciplinas", total_disciplinas)

aba_simulado, aba_edital = st.tabs(
    [
        "Simulados e Aula nos Erros",
        "Edital Verticalizado",
    ]
)

with aba_simulado:
    st.subheader("1. Gerar Simulado (1 a 60 questões)")
    col_t1, col_t2 = st.columns([2, 1])
    with col_t1:
        nome_simulado = st.text_input(
            "Assunto, disciplina ou concurso do simulado",
            value=st.session_state.tema_ativo,
            placeholder="Ex.: Direito Constitucional, PMAL, Crase...",
        )
    with col_t2:
        estilo_prova = st.selectbox(
            "Estilo das questões",
            options=[
                "Múltipla Escolha (A, B, C, D, E)",
                "Certo / Errado (Estilo Cebraspe)",
            ],
        )

    col_q1, col_q2 = st.columns([1, 2])
    with col_q1:
        qtd_questoes = st.number_input(
            "Quantidade de questões (máx. 60)",
            min_value=1,
            max_value=60,
            value=10,
            step=1,
        )
    with col_q2:
        foco_simulado = st.text_input(
            "Subtema específico (opcional)",
            placeholder="Ex.: Atos administrativos, Concordância verbal ou deixe em branco",
        )

    if st.button("Gerar simulado", type="primary"):
        st.session_state.tema_ativo = nome_simulado
        if not nome_simulado.strip():
            st.error("Digite o assunto ou concurso para gerar o simulado.")
        else:
            with st.spinner(
                f"Gerando {int(qtd_questoes)} questão(ões) de '{nome_simulado.strip()}'..."
            ):
                try:
                    questoes = gerar_simulado_estruturado(
                        nome_concurso_ou_prova=nome_simulado,
                        quantidade_questoes=int(qtd_questoes),
                        estilo_prova=estilo_prova,
                        disciplina_ou_foco=foco_simulado,
                        contexto_pdf=st.session_state.texto_pdf,
                    )
                    st.session_state.questoes_simulado = questoes
                    st.session_state.simulado_corrigido = False
                    st.session_state.resultado_correcao = None
                    st.session_state.aula_erros_texto = ""
                    st.rerun()
                except Exception as exc:
                    st.error(f"Erro ao gerar simulado: {exc}")

    questoes_atuais = st.session_state.questoes_simulado
    if questoes_atuais:
        st.divider()
        st.subheader(f"2. Resolva o Simulado ({len(questoes_atuais)} questões)")

        with st.form("form_resolucao_simulado"):
            for q in questoes_atuais:
                st.markdown(f"**Questão {q['numero']}** — *{q['topico']}*")
                st.write(q["enunciado"])
                opcoes = ["Deixar em branco"] + q["alternativas"]
                st.radio(
                    f"Sua resposta da Questão {q['numero']}",
                    options=opcoes,
                    key=f"resp_q_{q['numero']}",
                    label_visibility="collapsed",
                )
                st.markdown("---")

            enviar_correcao = st.form_submit_button("Finalizar e corrigir simulado", type="primary")

        if enviar_correcao:
            acertos = 0
            erros_lista = []
            detalhes = []

            for q in questoes_atuais:
                escolha = st.session_state.get(f"resp_q_{q['numero']}", "Deixar em branco")
                if escolha == "Deixar em branco":
                    letra_ou_valor = ""
                elif q["gabarito"] in ("Certo", "Errado"):
                    letra_ou_valor = escolha
                else:
                    letra_ou_valor = escolha[0].upper()

                acertou = letra_ou_valor == q["gabarito"]
                if acertou:
                    acertos += 1
                else:
                    erros_lista.append(
                        {
                            "questao": q,
                            "resposta_usuario": escolha if escolha != "Deixar em branco" else "Em branco",
                        }
                    )

                detalhes.append(
                    {
                        "numero": q["numero"],
                        "topico": q["topico"],
                        "acertou": acertou,
                        "marcada": escolha,
                        "gabarito": q["gabarito"],
                        "explicacao_curta": q["explicacao_curta"],
                    }
                )

            st.session_state.simulado_corrigido = True
            st.session_state.resultado_correcao = {
                "total": len(questoes_atuais),
                "acertos": acertos,
                "erros": erros_lista,
                "detalhes": detalhes,
            }
            st.session_state.aula_erros_texto = ""

    if st.session_state.simulado_corrigido and st.session_state.resultado_correcao:
        res = st.session_state.resultado_correcao
        total = res["total"]
        acertos = res["acertos"]
        qtd_erros = len(res["erros"])
        aproveitamento = (acertos / total * 100) if total else 0.0

        st.divider()
        st.subheader("3. Resultado da Correção")
        c1, c2, c3 = st.columns(3)
        c1.metric("Acertos", f"{acertos}/{total}")
        c2.metric("Erros / Em branco", qtd_erros)
        c3.metric("Aproveitamento", f"{aproveitamento:.1f}%")

        with st.expander("Ver gabarito questão por questão", expanded=False):
            for item in res["detalhes"]:
                status = "ACERTOU" if item["acertou"] else "ERROU"
                st.markdown(
                    f"- **Q{item['numero']} ({status})** — *{item['topico']}* | "
                    f"Sua resposta: `{item['marcada']}` | Gabarito: `{item['gabarito']}`"
                )
                if item["explicacao_curta"]:
                    st.caption(item["explicacao_curta"])

        if qtd_erros == 0:
            st.success("Parabéns! Você acertou 100% das questões deste simulado.")
        else:
            st.warning(
                f"Você errou ou deixou em branco {qtd_erros} questão(ões). "
                "Clique abaixo para receber uma aula precisa focada apenas nos seus erros."
            )
            if st.button("Gerar aula precisa sobre os meus erros", type="primary"):
                with st.spinner("Preparando aula focada exclusivamente nos erros cometidos..."):
                    try:
                        aula_gerada = gerar_aula_sobre_erros(
                            tema_simulado=st.session_state.tema_ativo,
                            questoes_erradas=res["erros"],
                            contexto_pdf=st.session_state.texto_pdf,
                        )
                        st.session_state.aula_erros_texto = aula_gerada
                    except Exception as exc:
                        st.error(f"Erro ao gerar aula dos erros: {exc}")

        if st.session_state.aula_erros_texto:
            st.divider()
            st.subheader("4. Aula Focada nos Seus Erros")
            st.markdown(st.session_state.aula_erros_texto)

with aba_edital:
    nome_edital_ref = st.text_input(
        "Nome do edital / referência",
        value=st.session_state.tema_ativo,
        placeholder="Ex.: PMAL, CBMAL...",
    )
    st.subheader(f"Edital Verticalizado — {nome_edital_ref or 'Geral'}")
    st.write("Envie o PDF ou cole o texto do edital para que os simulados sigam os tópicos exatos.")

    titulo_edital = st.text_input(
        "Título / identificação",
        value=f"Edital {nome_edital_ref}".strip(),
    )
    edital_pdf = st.file_uploader("Enviar PDF do edital", type=["pdf"], key="upload_edital_pdf")
    texto_colado = st.text_area(
        "Ou cole o texto do edital aqui",
        height=180,
        placeholder="Cole aqui o conteúdo programático...",
    )

    if st.button("Absorver edital verticalizado", type="primary"):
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
                        titulo_edital=titulo_edital.strip() or f"Edital {chave_edital}",
                        texto_edital=texto_final_edital,
                    )
                    st.success(
                        f"Edital absorvido ({resultado_edital['blocos_processados']} bloco(s) processado(s))."
                    )
                    st.rerun()
                except Exception as exc:
                    st.error(f"Erro ao absorver edital: {exc}")

    st.divider()
    edital_salvo = obter_edital_salvo(nome_edital_ref)
    if not edital_salvo:
        st.info("Nenhum edital verticalizado salvo para essa referência ainda.")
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
                        st.markdown("- Conteúdo conforme o edital")
