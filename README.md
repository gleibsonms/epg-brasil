# RPG EPG — Brazil-only filter

Este repositório é um template para criar um novo RPG (EPG-based) contendo **apenas canais brasileiros** a partir de um arquivo `epg.xml`.

**Observação:** eu tentei acessar o link que você enviou (`https://epg.brtwo.fyi/epg.xml`) mas deu erro 404. Por isso criei este template que você pode usar localmente ou apontar para um URL funcional.

## O que tem aqui

- `filter_epg.py` — script Python que filtra `epg.xml` removendo canais que **não** são brasileiros.
- `sample_config.json` — configurações e heurísticas para identificar canais brasileiros (editar conforme necessário).
- `channels.json` — (gerado após rodar o script) lista dos canais brasileiros.
- `epg_filtered.xml` — (gerado) o EPG contendo apenas os canais brasileiros e seus programas.
- `.gitignore` — ignorar arquivos temporários.

## Como usar (passo-a-passo)

1. Clone este repositório no seu computador ou crie um novo repo no GitHub e envie estes arquivos.
2. Coloque o arquivo `epg.xml` (o que você me enviou) na raiz do repositório, ou use uma URL válida.
3. (Recomendado) Crie um ambiente Python:
   ```bash
   python -m venv .venv
   source .venv/bin/activate   # Linux / macOS
   .venv\Scripts\activate    # Windows PowerShell
   pip install -r requirements.txt
   ```
   *O script usa apenas bibliotecas da stdlib (xml), então `requirements.txt` não é estritamente necessário.*

4. Rodar o filtro:
   ```bash
   python filter_epg.py --input epg.xml --output out/
   ```
   ou forneça uma URL:
   ```bash
   python filter_epg.py --url "https://exemplo.com/epg.xml" --output out/
   ```

5. Saída:
   - `out/epg_filtered.xml` — novo EPG com apenas canais brasileiros.
   - `out/channels.json` — metadados dos canais inclusos (nome, id, language, icon).

6. Commit e envie para o GitHub:
   ```bash
   git init
   git add .
   git commit -m "Template: filtro EPG BR"
   git branch -M main
   git remote add origin <seu_repo_url>
   git push -u origin main
   ```

## Personalização
Edite `sample_config.json` para ajustar heurísticas (palavras-chave, patterns em channel id, etc).

Se quiser que eu já gere o EPG filtrado, por favor envie o `epg.xml` (faça upload aqui) ou corrija o link e eu procedo.

Bom trabalho — se quiser, eu adapto o script para gerar formatos específicos do RPG (JSON por canal, markdown, etc).
