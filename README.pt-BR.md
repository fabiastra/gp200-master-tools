# GP200 Master Tools

*Read in [English](README.md).*

*Leia o [Manual Completo (CLI & `config.toml`)](docs/MANUAL.pt-BR.md).*

Ferramentas de linha de comando orientadas a presets e blocos mestres para inspecionar, sincronizar, baixar e enviar (experimental) presets `.prst` da **Valeton GP-200** no macOS e Linux.

Defina seus amplificadores, gabinetes, curvas de EQ, layouts de footswitch e posições de repouso dos pedais de expressão uma única vez em presets mestres ou no `config.toml`, e propague tudo de forma limpa pelos demais bancos. O núcleo de leitura binária, exportação multi-formato e sincronização usa apenas a biblioteca padrão do Python 3.11+ (sem dependências externas). A comunicação bidirecional via USB-MIDI SysEx é habilitada pelo extra opcional `[midi]`.

## Recursos

- **`gp200 summary`**: Converte arquivos `.prst` em **HTML autônomo (`.html`)** (tema escuro, índice clicável, blocos ativos destacados por cor, `CTRLs` empilhados, cards por pedal `EXP` e impressão/PDF em A4 paisagem) ou **texto puro (`.txt`)** compacto para celular e terminal. Exibe pasta de origem, ordem da cadeia de sinal, roteamento do `FX LOOP` (`Send`/`Return` e modo `Series`/`Parallel`), parâmetros nomeados de cada efeito, atribuições `CTRL 1–8` e faixas dos pedais de expressão (`EXP 1A`, `EXP 1B`, `EXP 2`).
- **`gp200 sync`**: Sincronizador não-destrutivo guiado por regras em `config.toml`. Propaga blocos-base (`DST`, `AMP`, `NR`, `CAB`, `EQ`) a partir de patches mestres, blocos fixos (`[fixed_blocks]`), `Patch Vol`, níveis do `FX Loop`, permutações/regras de `CTRL` e limites de repouso de `EXP` (`EXP 1A max → EXP 2 min → EXP 1B max` e alinhamento de cortes do `CAB`) respeitando travas (`[locks]`) e proteções automáticas.
- **`gp200 pull`**: Baixa presets diretamente da memória flash da GP-200 (`01-A` a `64-D`), reconstrói arquivos `.prst` válidos de 1224 bytes com checksum atualizado e gera automaticamente o resumo em HTML.
- **`gp200 upload` *(Experimental)***: Envio direto para a memória flash da GP-200 via USB-MIDI SysEx com codificação em *nibbles* (`0x12`), lista de exclusão (`skip_upload`), backup opcional com data/hora (`--backup`), limpeza prévia de slots (`--clear`) e captura pós-reinicialização (`--pull`).

> **Aviso sobre o `gp200 upload`:** A escrita direta na flash via SysEx é um recurso experimental. Algumas versões de firmware da GP-200 apresentam remapeamento errático de parâmetros de `EXP`/`MOD`/`PRE` em importações em lote (tanto via SysEx quanto no *bulk import* do Editor oficial). Sempre faça backup antes, ou use o `gp200 sync` offline e importe os `.prst` gerados manualmente um a um pelo GP-200 Editor oficial.

## Instalação

```bash
git clone [https://github.com/fabiastra/gp200-master-tools.git](https://github.com/fabiastra/gp200-master-tools.git)
cd gp200-master-tools

python3 -m venv .venv
source .venv/bin/activate

# Núcleo CLI (summary + sync, sem dependências externas)
pip install -e .

# Opcional: suporte a leitura e envio USB-MIDI SysEx (mido + python-rtmidi)
pip install -e ".[midi]"


```

## Configuração

Copie o arquivo de exemplo e ajuste os caminhos e regras locais:

```bash
cp examples/config.example.toml config.toml


```

O arquivo `config.toml` é ignorado pelo `.gitignore` para manter caminhos pessoais, travas e arquivos `.prst` fora do repositório.

## Uso

### 1. Gerar resumos dos presets (HTML e TXT)

```bash
# Resumo padrão em HTML autônomo
gp200 summary

# Gerar os dois formatos (.html e .txt) de uma vez
gp200 summary --format all

# Informando diretório e formato texto explicitamente
gp200 summary --dir ~/Music/Valeton/presets --out presets_resumo.txt --format txt


```

### 2. Sincronizar blocos mestres, EQ fixo, CTRLs e pedais EXP (não-destrutivo)

```bash
gp200 sync

# Exibir os parâmetros atuais do banco mestre em formato TOML [overrides]
gp200 sync --dump-masters --source-bank 1


```

Os arquivos sincronizados são sempre gravados em `output_dir` com checksum recalculado; os `.prst` originais nunca são alterados.

### 3. Baixar e enviar presets via USB-MIDI SysEx

Feche o **GP-200 Editor** oficial antes de abrir a porta USB-MIDI.

```bash
# Listar portas MIDI disponíveis (macOS CoreMIDI / Linux ALSA)
gp200 upload --list-ports

# Baixar bancos ou slots específicos da GP-200 para pull_dir + resumo HTML
gp200 pull --banks 1-5,64
gp200 pull --slots 01-A,08-A,64-D

# [Experimental] Validar checksums e pacotes SysEx sem abrir portas MIDI
gp200 upload --dry-run

# [Experimental] Teste seguro em slot único (grava no slot 08-A)
gp200 upload --slot 08-A --preset 01-A

# [Experimental] Envio em lote com backup com data/hora, limpeza de slots e pull pós-reboot
gp200 upload --all --backup --clear --pull


```

> **Importante sobre `--clear` e `--backup`:** Por padrão, o `gp200 upload` **não** faz backup automático (`--backup` vem desligado). A flag `--clear` apenas apaga os slots de destino antes da gravação — se quiser salvar um backup com data/hora (`99_backup YYYY-MM-DD_HH-MM-SS` em `paths.backup_dir`) antes de limpar ou sobrescrever, passe `--backup` explicitamente (ex.: `gp200 upload --all --backup --clear`).

## Notas sobre o Formato Binário `.prst`

* **Checksum**: Os 2 bytes finais armazenam a soma de 16 bits em big-endian de todos os bytes anteriores (`struct.pack(">H", sum(buf[:-2]) & 0xFFFF)`).
* **Máscara de `CTRL 1–8**`: Apenas os bits `0..10` (`mask & 0x07FF`) representam os 11 slots de efeito (`PRE` a `VOL`). Os bits `11..15` podem conter lixo de memória e são filtrados.
* **Pedais de Expressão**: Os valores de repouso do mestre seguem a prioridade (`EXP 1A` ponta/`MAX` → `EXP 2` calcanhar/`MIN` → `EXP 1B` ponta/`MAX`), mantendo os destinos alinhados sem sobrescrever o extremo de efeito.

## Desenvolvimento

```bash
pip install -e ".[dev,midi]"
ruff check src/ tests/
pytest -v


```

## Licença

MIT — veja [LICENSE](LICENSE).