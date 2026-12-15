def init_db():
    conn = sqlite3.connect(DB_PATH)
    cur = conn.cursor()
    cur.execute(
        """
        CREATE TABLE IF NOT EXISTS revisoes (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            banca TEXT NOT NULL DEFAULT 'PMAL (Cebraspe — Certo/Errado)',
            topico TEXT NOT NULL,
            pergunta TEXT NOT NULL,
            resposta_correta TEXT NOT NULL,
            explicacao TEXT NOT NULL,
            intervalo_dias INTEGER DEFAULT 1,
            proxima_revisao TEXT NOT NULL,
            criado_em TEXT NOT NULL
        )
        """
    )

    cur.execute("PRAGMA table_info(revisoes)")
    colunas_existentes = {row[1] for row in cur.fetchall()}

    if "banca" not in colunas_existentes:
        cur.execute(
            "ALTER TABLE revisoes ADD COLUMN banca TEXT NOT NULL DEFAULT 'PMAL (Cebraspe — Certo/Errado)'"
        )

    conn.commit()
    conn.close()
