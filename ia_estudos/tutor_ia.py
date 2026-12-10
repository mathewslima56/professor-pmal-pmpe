import os
import sqlite3
import datetime
from google import genai
from google.genai import types
from rich.console import Console
from rich.markdown import Markdown
from rich.panel import Panel

console = Console()

# ==========================================
# 1. BANCO DE DADOS (MEMÓRIA E REVISÃO DIÁRIA)
# ==========================================
DB_NAME = "memoria_estudos.db"

def iniciar_banco():
    conn = sqlite3.connect(DB_NAME)
    cursor = conn.cursor()
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS revisoes (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            topico TEXT NOT NULL,
            resumo_erro TEXT,
            nivel_srs INTEGER DEFAULT 0,
            proxima_revisao DATE NOT NULL,
            criado_em DATE NOT NULL
        )
    """)
    conn.commit()
    conn.close()

def adicionar_topico_revisao(topico: str, resumo_erro: str = ""):
    """Salva um tópico para revisão espaçada (começa com revisão em 1 dia)."""
    conn = sqlite3.connect(DB_NAME)
    cursor = conn.cursor()
    hoje = datetime.date.today()
    amanha = hoje + datetime.timedelta(days=1)
    cursor.execute(
        "INSERT INTO revisoes (topico, resumo_erro, nivel_srs, proxima_revisao, criado_em) VALUES (?, ?, ?, ?, ?)",
        (topico, resumo_erro, 0, amanha.isoformat(), hoje.isoformat())
    )
    conn.commit()
    conn.close()
    return f"Tópico '{topico}' salvo! Primeira revisão agendada para {amanha.strftime('%d/%m/%Y')}."

def buscar_revisoes_hoje():
    """Busca todos os tópicos que venceram hoje ou estão atrasados."""
    conn = sqlite3.connect(DB_NAME)
    cursor = conn.cursor()
    hoje = datetime.date.today().isoformat()
    cursor.execute(
        "SELECT id, topico, resumo_erro, nivel_srs FROM revisoes WHERE proxima_revisao <= ?",
        (hoje,)
    )
    itens = cursor.fetchall()
    conn.close()
    return itens

def atualizar_revisao(item_id: int, acertou: bool):
    """Atualiza o intervalo da repetição espaçada conforme o desempenho."""
    intervalos = [1, 3, 7, 15, 30, 60]
    conn = sqlite3.connect(DB_NAME)
    cursor = conn.cursor()
    cursor.execute("SELECT nivel_srs FROM revisoes WHERE id = ?", (item_id,))
    row = cursor.fetchone()
    if not row:
        conn.close()
        return

    nivel_atual = row[0]
    if acertou:
        novo_nivel = min(nivel_atual + 1, len(intervalos) - 1)
    else:
        novo_nivel = 0  # Se errou, volta para revisão de 1 dia

    dias = intervalos[novo_nivel]
    proxima_data = datetime.date.today() + datetime.timedelta(days=dias)
    cursor.execute(
        "UPDATE revisoes SET nivel_srs = ?, proxima_revisao = ? WHERE id = ?",
        (novo_nivel, proxima_data.isoformat(), item_id)
    )
    conn.commit()
    conn.close()
    return proxima_data.strftime("%d/%m/%Y")

# ==========================================
# 2. CONFIGURAÇÃO DA IA (CÉREBRO DO TUTOR)
# ==========================================
SYSTEM_PROMPT = """
Você é um Tutor Especialista em Estudos, Simulados e Memorização de Alta Performance.
Suas regras:
1. Seja direto, técnico, didático e estruturado em Português.
2. Sempre priorize Recuperação Ativa: faça perguntas curtas antes de entregar respostas longas.
3. No modo SIMULADO:
   - Crie questões no estilo solicitado (Certo/Errado, múltipla escolha, discursiva ou casos práticos).
   - Não dê o gabarito antes do aluno responder, a menos que ele peça explicitamente.
   - Ao corrigir, aponte: (a) por que está certo/errado, (b) a pegadinha do tema e (c) o que precisa ser revisado.
4. No modo MEMORIZAÇÃO:
   - Use flashcards ativos, lacunas para completar, comparações e mnemônicos.
5. Nunca invente artigos de lei, dados técnicos ou datas; se algo exigir conferência normativa atualizada, avise.
"""

def criar_cliente_ia():
    api_key = os.environ.get("GEMINI_API_KEY")
    if not api_key:
        raise ValueError("Defina a variável de ambiente GEMINI_API_KEY antes de rodar.")
    return genai.Client(api_key=api_key)

# ==========================================
# 3. MODOS DE OPERAÇÃO (CHAT, SIMULADO, REVISÃO)
# ==========================================
def modo_revisao_diaria(client):
    itens = buscar_revisoes_hoje()
    if not itens:
        console.print("[bold green]Nenhuma revisão pendente para hoje! Você está em dia.[/bold green]")
        return

    console.print(Panel(f"[bold yellow]Você tem {len(itens)} tópico(s) para revisar hoje![/bold yellow]"))

    for item_id, topico, resumo_erro, nivel in itens:
        console.print(f"\n[bold cyan]Tópico:[/bold cyan] {topico} (Nível SRS: {nivel})")
        prompt_pergunta = (
            f"Crie UMA pergunta curta e direta de recuperação ativa para testar se o aluno "
            f"memorizou o tópico: '{topico}'. Contexto de erro anterior: '{resumo_erro}'. "
            f"Não dê a resposta agora."
        )
        resp = client.models.generate_content(
            model="gemini-2.5-flash",
            contents=prompt_pergunta,
            config=types.GenerateContentConfig(system_instruction=SYSTEM_PROMPT)
        )
        console.print(Markdown(resp.text))

        resposta_usuario = input("\nSua resposta: ")

        prompt_avaliacao = (
            f"Tópico: {topico}\nPergunta feita: {resp.text}\nResposta do aluno: {resposta_usuario}\n"
            f"Avalie se o aluno acertou o núcleo do conceito. Comece a resposta exatamente com "
            f"'[ACERTOU]' ou '[ERROU]' e depois dê uma explicação curta e objetiva."
        )
        avaliacao = client.models.generate_content(
            model="gemini-2.5-flash",
            contents=prompt_avaliacao,
            config=types.GenerateContentConfig(system_instruction=SYSTEM_PROMPT)
        )
        console.print(Markdown(avaliacao.text))

        acertou = "[ACERTOU]" in avaliacao.text.upper()
        proxima_data = atualizar_revisao(item_id, acertou)
        console.print(f"[dim]Próxima revisão agendada para: {proxima_data}[/dim]")

def menu_principal():
    iniciar_banco()
    client = criar_cliente_ia()
    chat = client.chats.create(
        model="gemini-2.5-flash",
        config=types.GenerateContentConfig(system_instruction=SYSTEM_PROMPT)
    )

    console.print(Panel.fit(
        "[bold white]IA DE ESTUDOS, SIMULADOS E MEMORIZAÇÃO[/bold white]\n"
        "Comandos especiais:\n"
        "  [cyan]/revisar[/cyan]  -> Inicia sua bateria de memorização diária (SRS)\n"
        "  [cyan]/salvar[/cyan]   -> Salva um tópico/erro para revisar amanhã\n"
        "  [cyan]/simulado[/cyan] -> Gera um simulado personalizado\n"
        "  [cyan]/sair[/cyan]     -> Encerra o programa",
        border_style="blue"
    ))

    while True:
        user_input = input("\nVocê: ").strip()
        if not user_input:
            continue

        if user_input.lower() == "/sair":
            break

        elif user_input.lower() == "/revisar":
            modo_revisao_diaria(client)

        elif user_input.lower() == "/salvar":
            topico = input("Qual tópico quer memorizar? ")
            erro = input("Alguma observação ou pegadinha desse tema? (opcional): ")
            msg = adicionar_topico_revisao(topico, erro)
            console.print(f"[green]{msg}[/green]")

        elif user_input.lower() == "/simulado":
            tema = input("Tema/Matéria do simulado: ")
            qtd = input("Quantidade de questões: ")
            estilo = input("Estilo (ex: Certo/Errado, Múltipla Escolha, Discursiva): ")
            pedido = (
                f"Monte um simulado de {qtd} questões sobre '{tema}' no estilo '{estilo}'. "
                f"Apresente apenas as questões numeradas agora e aguarde minhas respostas."
            )
            console.print("[dim]Gerando simulado...[/dim]")
            response = chat.send_message(pedido)
            console.print(Markdown(response.text))

        else:
            response = chat.send_message(user_input)
            console.print(Markdown(response.text))

if __name__ == "__main__":
    menu_principal()