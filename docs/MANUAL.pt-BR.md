# Manual Completo — GP200 Master Tools

*Read in [English](MANUAL.md).*

Guia de referência de todos os comandos CLI, flags, regras do `config.toml` e receitas práticas para o **GP200 Master Tools** (`gp200`).

## Índice

1. [Visão Geral e Conceito](#1-visão-geral-e-conceito)
2. [Referência de Comandos (CLI)](#2-referência-de-comandos-cli)
   - [`gp200 summary`](#gp200-summary)
   - [`gp200 sync`](#gp200-sync)
   - [`gp200 pull`](#gp200-pull)
   - [`gp200 upload` (Experimental)](#gp200-upload-experimental)
3. [Referência Completa do `config.toml`](#3-referência-completa-do-configtoml)
   - [`[paths]`](#paths)
   - [`[[rules]]` — Blocos e Níveis](#rules--blocos-e-níveis)
   - [`[fixed_blocks.<SLOT>]` — Blocos Fixos](#fixed_blocksslot--blocos-fixos)
   - [`[ctrl_remap]` — Rotação / Migração de CTRLs](#ctrl_remap--rotação--migração-de-ctrls)
   - [`[[ctrl_rules]]` — Regras de CTRLs](#ctrl_rules--regras-de-ctrls)
   - [`[[exp_rules]]` — Regras de Pedais de Expressão](#exp_rules--regras-de-pedais-de-expressão)
   - [`[locks]`, `[locks.auto]`, `[ctrl_locks]` e `[exp_locks]`](#locks-locksauto-ctrl_locks-e-exp_locks)
   - [`[exp]` — Política de Repouso dos Pedais EXP](#exp--política-de-repouso-dos-pedais-exp)
   - [`[midi]` — Comunicação USB-MIDI](#midi--comunicação-usb-midi)
   - [`[overrides]` — Sobrescritas Pontuais](#overrides--sobrescritas-pontuais)
4. [Receitas Práticas](#4-receitas-práticas)
5. [Fluxo Seguro Recomendado](#5-fluxo-seguro-recomendado)

---

## 1. Visão Geral e Conceito

O fluxo do **GP200 Master Tools** parte de uma regra de segurança: **seus arquivos `.prst` originais nunca são sobrescritos**.

- Você mantém seus presets-base em `presets_dir` (por exemplo, exportados da pedaleira).
- O `gp200 sync` lê esses arquivos, aplica as regras do `config.toml`, recalcula o checksum binário de 16 bits e grava cópias atualizadas em `output_dir`.
- O `gp200 summary` gera catálogos legíveis (`.html` interativo pronto para PDF e `.txt` compacto) de qualquer pasta de `.prst`.
- O `gp200 pull` lê diretamente da memória flash da GP-200 via USB-MIDI para `pull_dir`.
- O `gp200 upload` *(experimental)* grava `.prst` direto na flash via USB-MIDI SysEx.

**Nomes dos 11 módulos (slots) usados nas regras:**

| Slot | Nome | Descrição |
| :---: | :---: | :--- |
| 0 | `PRE` | Pré-efeitos (Comp, Pitch, Hammy, Detune, Hold, etc.) |
| 1 | `WAH` | Wah / Filtro / Pitch no slot Wah |
| 2 | `DST` | Overdrive, Distortion, Fuzz, Boost |
| 3 | `AMP` | Amplificador |
| 4 | `NR` | Noise Gate (ou Auto Swell) |
| 5 | `CAB` | Gabinete nativo ou User IR |
| 6 | `EQ` | Equalizador |
| 7 | `MOD` | Modulação (Chorus, Tremolo, Phaser, Flanger, etc.) |
| 8 | `DLY` | Delay |
| 9 | `RVB` | Reverb |
| 10 | `VOL` | Volume |

> **Dica:** Para consultar rapidamente as flags no terminal, execute `gp200 --help` ou `gp200 <comando> --help`.

---

## 2. Referência de Comandos (CLI)

### `gp200 summary`

Lê todos os arquivos `.prst` de uma pasta e exporta resumos detalhados com cadeia de sinal, `FX Loop`, parâmetros nomeados, `CTRLs` e pedais `EXP`.

| Flag | Tipo / Valores | Padrão | Descrição |
| :--- | :--- | :--- | :--- |
| `--dir PATH` | Pasta | `paths.presets_dir` | Pasta contendo os arquivos `.prst`. |
| `--out PATH` | Arquivo | `<dir>/presets_summary.html` | Caminho base de saída (a extensão se adapta ao `--format`). |
| `--format` | `html`, `txt`, `all` | `html` | Formato de saída (`all` gera `.html` e `.txt`). |
| `--config PATH` | Arquivo | `./config.toml` | Arquivo de configuração alternativo. |

**Exemplos:**

```bash
# Gera presets_summary.html na pasta presets_dir do config.toml
gp200 summary

# Gera HTML e TXT de uma pasta específica
gp200 summary --dir ~/Music/Valeton/atualizados --format all

# Gera apenas TXT com nome customizado
gp200 summary --dir ./meus_patches --out ./resumo_celular.txt --format txt

```

> **Gerando PDF:** Abra o `.html` no navegador e pressione `Cmd + P` (macOS) ou `Ctrl + P` (Linux) → *Salvar como PDF*. O layout de impressão já é configurado para **A4 paisagem**, oculta o índice/botões de topo e evita cortar presets entre páginas.

---

### `gp200 sync`

Aplica todas as regras declaradas no `config.toml` (blocos, EQ fixo, `Patch Vol`, `FX Loop`, `CTRLs` e `EXP`) de forma não-destrutiva e grava os novos `.prst` em `output_dir`.

| Flag | Tipo / Valores | Padrão | Descrição |
| --- | --- | --- | --- |
| `--dir PATH` | Pasta | `paths.presets_dir` | Pasta dos presets de origem. |
| `--out-dir PATH` | Pasta | `paths.output_dir` | Pasta de destino dos presets sincronizados. |
| `--config PATH` | Arquivo | `./config.toml` | Arquivo TOML de regras a usar. |
| `--dump-masters` | Flag | `false` | Apenas imprime no terminal um bloco `[overrides]` lido dos presets mestres (não altera arquivos). |
| `--source-bank N` | Inteiro (`1..64`) | `1` | Número do banco usado junto com `--dump-masters`. |

**Exemplos:**

```bash
# Sincronização normal usando o config.toml da pasta atual
gp200 sync

# Testar regras gravando em outra pasta sem mexer no output_dir padrão
gp200 sync --out-dir /tmp/teste_sync

# Usar um arquivo de regras alternativo
gp200 sync --config ./regras_show.toml

# Inspecionar os valores atuais do Banco 01 em formato [overrides]
gp200 sync --dump-masters --source-bank 1

```

> **Convenção de nomes:** O `gp200 sync` identifica banco e canal pelo prefixo do arquivo no formato `XX-Y` (ex.: `01-A Limpinho.prst`, `64-D Oct Synth.prst`). Arquivos sem esse prefixo são ignorados pelo sync.

---

### `gp200 pull`

Baixa presets diretamente da memória flash da GP-200 via USB-MIDI SysEx, reconstrói arquivos `.prst` válidos de 1224 bytes com checksum correto e gera o `presets_summary.html` na pasta de destino.

> **Pré-requisito:** Instale o extra MIDI (`pip install -e ".[midi]"`) e **feche o GP-200 Editor oficial** antes de executar.

| Flag | Tipo / Valores | Padrão | Descrição |
| --- | --- | --- | --- |
| `--banks SPEC` | Ex.: `1-5,64` | `midi.pull_banks` | Bancos ou intervalos a baixar (cada banco puxa os 4 canais `A–D`). |
| `--slots SPEC` | Ex.: `01-A,08-A,64-D` | — | Slots específicos a baixar (pode ser combinado com `--banks`). |
| `--out-dir PATH` | Pasta | `paths.pull_dir` | Pasta onde os `.prst` baixados serão salvos. |
| `--config PATH` | Arquivo | `./config.toml` | Arquivo de configuração alternativo. |
| `--port TEXT` | Texto | `midi.port_hint` (`GP-200`) | Trecho do nome da porta MIDI. |
| `--no-summary` | Flag | `false` | Baixa os `.prst` sem gerar `presets_summary.html`. |

*(Se nem `--banks`, `--slots`, nem `midi.pull_banks` forem informados, o comando puxa os mesmos slots encontrados em `paths.presets_dir`.)*

**Exemplos:**

```bash
# Baixar bancos 1 a 5 e o banco 64
gp200 pull --banks 1-5,64

# Baixar apenas dois slots pontuais para conferir
gp200 pull --slots 01-A,64-D --out-dir /tmp/check_gp200

# Baixar usando pull_banks do config.toml sem gerar HTML
gp200 pull --no-summary

```

---

### `gp200 upload` *(Experimental)*

Envia arquivos `.prst` para a memória flash da GP-200 via USB-MIDI SysEx (`0x12`), além de incluir ferramentas de diagnóstico MIDI (`--list-ports`, `--dry-run`, `--sniff`).

> **Aviso:** Algumas versões de firmware da GP-200 podem remanejar parâmetros de `EXP`/`MOD`/`PRE` em gravações em lote (tanto via SysEx quanto no *bulk import* do Editor oficial). Sempre faça backup antes, use `skip_upload` para presets sensíveis ou importe manualmente pelo GP-200 Editor oficial.

> **Importante sobre `--clear` e `--backup`:** O backup vem **desligado por padrão** (`--backup` é `false`). A flag `--clear` apenas limpa os slots de destino sem fazer backup antes. Sempre inclua `--backup` (ex.: `gp200 upload --all --backup --clear`) quando quiser salvar uma cópia `99_backup` com data/hora dentro de `paths.backup_dir`.

| Flag | Tipo / Valores | Padrão | Descrição |
| --- | --- | --- | --- |
| `--dir PATH` | Pasta | `paths.output_dir` | Pasta dos `.prst` a enviar. |
| `--config PATH` | Arquivo | `./config.toml` | Arquivo de configuração alternativo. |
| `--slot CODE` | `01-A`..`64-D` | `midi.test_slot` (`08-A`) | Slot único de destino quando `--all` não é usado. |
| `--preset CODE` | `01-A`..`64-D` | mesmo de `--slot` | Qual preset local enviar para `--slot` (ex.: mandar `01-A` para o slot de teste `08-A`). |
| `--all` | Flag | `false` | Envia todos os `.prst` da pasta para seus respectivos slots (pulando os listados em `midi.skip_upload`). |
| `--backup` | Flag | `false` | Faz backup dos presets atuais da GP-200 em uma pasta `99_backup YYYY-MM-DD_HH-MM-SS` dentro de `paths.backup_dir` antes de enviar. |
| `--backup-dir PATH` | Pasta | `paths.backup_dir` | Pasta-pai onde o `--backup` cria as pastas `99_backup`. |
| `--clear` | Flag | `false` | Limpa os slots de destino (`It's GP-200`) antes de enviar. **Não** faz backup a menos que `--backup` também seja passado. |
| `--pull` | Flag | `false` | Após o envio, pausa para você desligar/religar a GP-200 e puxa os slots gravados de volta para conferência + HTML. |
| `--pull-dir PATH` | Pasta | `paths.pull_dir` | Pasta usada pelo `--pull` pós-envio. |
| `--no-summary` | Flag | `false` | Pula a geração de HTML quando usado com `--pull`. |
| `--port TEXT` | Texto | `midi.port_hint` (`GP-200`) | Trecho do nome da porta MIDI. |
| `--delay SEG` | Float | `midi.patch_delay` (`0.60`) | Pausa em segundos entre um preset e o próximo. |
| `--chunk-delay SEG` | Float | `midi.chunk_delay` (`0.06`) | Pausa em segundos entre cada pacote SysEx (chunk). |
| `--dry-run` | Flag | `false` | Valida checksums e monta os pacotes SysEx sem abrir portas MIDI nem enviar nada. |
| `--list-ports` | Flag | `false` | Lista todas as portas MIDI detectadas no macOS/Linux e encerra. |
| `--sniff SEG` | Float | — | Escuta e imprime cabeçalhos SysEx recebidos da GP-200 por `N` segundos. |

**Exemplos:**

```bash
# 1. Conferir se a GP-200 aparece no sistema
gp200 upload --list-ports

# 2. Simular o envio sem tocar na pedaleira (checa checksums e skip_upload)
gp200 upload --all --dry-run

# 3. Teste seguro em um único slot vazio (grava o 01-A no slot 08-A)
gp200 upload --slot 08-A --preset 01-A

# 4. Envio completo com backup automático, limpeza prévia e conferência pós-reboot
gp200 upload --all --backup --clear --pull

# 5. Monitorar mensagens SysEx recebidas por 10 segundos
gp200 upload --sniff 10

```

---

## 3. Referência Completa do `config.toml`

O `gp200` procura automaticamente por `./config.toml` na pasta atual (a menos que você passe `--config`). Todas as regras aplicáveis a um preset são executadas nesta ordem dentro de uma única passada:

1. `[[rules]]` (blocos, `[fixed_blocks]`, `Patch Vol`, `FX Loop` + alinhamento de `EXP` ligado aos blocos copiados)
2. `[ctrl_remap]` (rotação/permuta de `CTRLs` existentes)
3. `[[ctrl_rules]]` (definição ou cópia de `CTRLs`)
4. `[[exp_rules]]` (padronização explícita de `EXP 1A`, `EXP 1B` ou `EXP 2`)
5. Recálculo automático do checksum e gravação em `output_dir`.

---

### `[paths]`

Define os diretórios padrão (suporta `~` para a pasta do usuário).

```toml
[paths]
presets_dir = "~/Music/Valeton/01_base"        # Origem (somente leitura)
output_dir  = "~/Music/Valeton/02_atualizados" # Destino do `gp200 sync` e origem padrão do `upload`
pull_dir    = "~/Music/Valeton/03_da_gp200"    # Destino do `gp200 pull`
backup_dir  = "~/Music/Valeton"                # Pasta-pai para `99_backup_YYYY-MM-DD_HH-MM-SS`

```

---

### `[[rules]]` — Blocos e Níveis

Você pode declarar quantas tabelas `[[rules]]` precisar. Cada regra escolhe uma fonte e propaga blocos/níveis para bancos ou patches específicos.

| Chave | Tipo | Padrão | Descrição |
| --- | --- | --- | --- |
| `name` | String | `"Rule N"` | Nome amigável exibido no relatório do `gp200 sync`. |
| `source` | String | `"bank:01"` | Origem dos dados: `"bank:01"` casa por canal (`01-A → XX-A`, `01-B → XX-B`, etc.); `"01-A"` usa sempre o mesmo patch como molde. |
| `target_banks` | Lista de ints | `[]` | Bancos que receberão a regra (ex.: `[2, 3, 4]`). |
| `target_patches` | Lista de códigos | `[]` | Patches individuais que receberão a regra (ex.: `["05-A", "64-C"]`). |
| `exclude_patches` | Lista de códigos | `[]` | Patches ignorados por esta regra mesmo estando em `target_banks`. |
| `blocks` | Lista de slots | `[]` | Módulos a sincronizar (ex.: `["DST", "AMP", "NR", "CAB", "EQ"]`). Copia modelo e parâmetros, **preservando se o bloco está ON ou OFF** no destino. |
| `block_sources` | Tabela `{ SLOT = ORIGEM }` | `{}` | Sobrescreve a fonte de blocos específicos. Aceita um patch (`"01-A"`) ou `"config"` (lê de `[fixed_blocks.<SLOT>]`). |
| `patch_vol` | Booleano | `true` | Copia o `Patch Vol` da fonte. |
| `fx_loop` | Booleano | `true` | Copia os níveis `Send` e `Return` do `FX Loop` da fonte. |
| `fx_loop_pos` | Booleano | `false` | Copia as posições de `Send`/`Return` do `FX Loop` na cadeia e o modo `Series`/`Parallel` da fonte (preservando a ordem dos 11 módulos de cada preset). |
| `include_source` | Booleano | `true` se `bank:XX`, senão `false` | Se `true`, também grava os próprios presets da fonte em `output_dir` (e aplica neles `block_sources = "config"` ou `[overrides]`). |

**Exemplo:**

```toml
[[rules]]
name = "Bancos Principais (02-04)"
source = "bank:01"
target_banks = [2, 3, 4]
blocks = ["DST", "AMP", "NR", "CAB", "EQ"]
block_sources = { EQ = "config" }
patch_vol = true
fx_loop = true
include_source = true

[[rules]]
name = "Banco 64 (exceto 64-C)"
source = "01-A"
target_banks = [64]
exclude_patches = ["64-C"]
blocks = ["AMP", "CAB", "EQ"]
block_sources = { EQ = "config" }
patch_vol = false
fx_loop = true
include_source = false

```

---

### `[fixed_blocks.<SLOT>]` — Blocos Fixos

Permite definir o modelo e os parâmetros de um bloco diretamente no `config.toml` (sem depender de nenhum `.prst` mestre). É ativado quando `block_sources = { EQ = "config" }` (ou automaticamente se `enabled = true` e o bloco não tiver outro `block_sources`).

| Chave | Tipo | Descrição |
| --- | --- | --- |
| `enabled` | Booleano | Liga/desliga a aplicação do bloco fixo (padrão `true`). |
| `model` | String (opcional) | Nome exato do modelo conforme cadastrado em `src/gp200/effects.py` (ex.: `"Guitar EQ 1"`). |
| `user_ir` | Inteiro (opcional, só `CAB`) | Número do User IR (`1..20`) quando usado em `[fixed_blocks.CAB]`. |
| `<Param>` | Número | Nome do parâmetro (use aspas se tiver ponto ou número no início, ex.: `"125Hz"`, `"1.6kHz"`) ou índice `0..14`. |

**Exemplo:**

```toml
[fixed_blocks.EQ]
enabled = true
model = "Guitar EQ 1"
"125Hz" = -7
"400Hz" = -4
"800Hz" = 0
"1.6kHz" = -2
"4kHz" = -6
Vol = 74

```

---

### `[ctrl_remap]` — Rotação / Migração de CTRLs

Move ou rotaciona atribuições de `CTRL 1–8` **simultaneamente**, preservando combinações/cenas complexas já salvas em cada preset.

| Chave | Tipo | Descrição |
| --- | --- | --- |
| `enabled` | Booleano | **Mantenha `false` no dia a dia!** Só ligue quando quiser rodar uma migração única, para não rotacionar duas vezes. |
| `moves` | Lista de strings | Lista de movimentos no formato `"ORIGEM -> DESTINO"` (ex.: `["5 -> 1", "1 -> 6", "6 -> 5"]`). Se uma origem não for destino de ninguém, ela é zerada. |
| `target_banks` | Lista de ints | Bancos afetados (se `target_banks` e `target_patches` ficarem vazios, aplica a todos os presets). |
| `target_patches` | Lista de códigos | Patches específicos afetados. |
| `exclude_patches` | Lista de códigos | Patches ignorados na rotação. |

---

### `[[ctrl_rules]]` — Regras de CTRLs

Define atribuições fixas para os footswitches `CTRL 1–8` ou copia de um preset/banco mestre.

| Chave | Tipo | Padrão | Descrição |
| --- | --- | --- | --- |
| `name` | String | `"CTRL Rule N"` | Nome da regra no relatório. |
| `source` | String (opcional) | — | Copia os `ctrls` de `"bank:01"` ou `"01-A"`. |
| `ctrls` | Lista de ints (`1..8`) | `[1, 2, 3, 4, 5, 6]` | Quais números de `CTRL` copiar quando `source` está definido. |
| `assignments` | Tabela `{ "N" = ["SLOT", ...] }` | `{}` | Define explicitamente os blocos acionados por cada `CTRL` (sobrescreve `source` se ambos forem usados). Lista vazia `[]` limpa o CTRL. |
| `target_banks` | Lista de ints | `[]` | Bancos alvo. |
| `target_channels` | Lista (`"A"`..`"D"`) | `[]` | Filtra por canal dentro de `target_banks` (ex.: `["A", "B"]`). |
| `target_patches` | Lista de códigos | `[]` | Patches alvo específicos. |
| `exclude_patches` | Lista de códigos | `[]` | Exceções ignoradas pela regra. |
| `include_source` | Booleano | `false` | Inclui o próprio patch de origem. |

**Exemplo:**

```toml
[[ctrl_rules]]
name = "CTRLs Canais A e B"
target_banks = [1, 2, 3, 4]
target_channels = ["A", "B"]
assignments = { "1" = ["PRE"], "2" = ["DST"], "3" = ["DLY"], "4" = ["MOD"], "5" = ["RVB"], "6" = ["EQ", "VOL"] }

```

---

### `[[exp_rules]]` — Regras de Pedais de Expressão

Padroniza alvos e faixas (`min` / `max`) nos 3 slots internos de `EXP 1A`, `EXP 1B` ou `EXP 2`.

| Chave | Tipo | Padrão | Descrição |
| --- | --- | --- | --- |
| `name` | String | `"EXP Rule N"` | Nome da regra no relatório. |
| `pedal` | String | `"EXP 1A"` | `"EXP 1A"`, `"EXP 1B"` ou `"EXP 2"`. |
| `mode` | String | `"update"` | `"update"` altera apenas alvos já existentes no preset; `"merge"` altera existentes e preenche slots vazios; `"replace"` sobrescreve os 3 slots do pedal (limpando sobras). |
| `source` | String (opcional) | — | Patch ou banco (`"01-A"`, `"bank:01"`) usado quando `min` ou `max` usa `"source"`. |
| `target_banks` / `target_channels` / `target_patches` / `exclude_patches` | Listas | `[]` | Mesmos filtros de `[[ctrl_rules]]`. |

Cada alvo é declarado em uma sub-tabela **`[[exp_rules.targets]]`**:

| Chave | Valores aceitos | Descrição |
| --- | --- | --- |
| `block` | `"VOL"`, `"CAB"`, `"AMP"`, ... | Módulo controlado pelo pedal. |
| `param` | Nome (`"Vol"`, `"LowCut"`) ou índice `0..14` | Parâmetro do módulo. |
| `min` / `max` | Número, `"master"` ou `"source"` | Valor fixo (ex.: `60.0`), `"master"` (lê o valor atual do parâmetro no próprio módulo sincronizado) ou `"source"` (copia o `min`/`max` do pedal no patch definido em `source`). |

**Exemplo:**

```toml
[[exp_rules]]
name = "EXP 1A Volume seguindo 01-A"
pedal = "EXP 1A"
mode = "update"
source = "01-A"
target_banks = [1, 2, 3, 4]

[[exp_rules.targets]]
block = "VOL"
param = "Vol"
min = "source"
max = "source"

```

---

### `[locks]`, `[locks.auto]`, `[ctrl_locks]` e `[exp_locks]`

Protegem presets ou blocos especiais contra sobrescrita:

```toml
# Travas manuais de blocos por preset
[locks]
"64-C" = ["AMP", "CAB", "EQ"]

# Proteções automáticas inteligentes
[locks.auto]
preserve_auto_swell = true         # Nunca sobrescreve o slot NR se ele contiver Auto Swell
preserve_native_cab_banks = [5]    # Nos bancos listados, protege gabinetes nativos (não-User IR)
preserve_different_eq_model = true # Protege o slot EQ se o modelo for diferente (ex.: Hyper EQ vs Guitar EQ 1)

# Travas manuais de CTRLs por preset
[ctrl_locks]
"04-C" = [1, 5]

# Travas manuais de pedais EXP por preset
[exp_locks]
"04-A" = ["EXP 1A"]

```

---

### `[exp]` — Política de Repouso dos Pedais EXP

Quando um bloco (ex.: `AMP` ou `CAB`) é copiado de um preset mestre, o sincronizador resolve o **valor de repouso** do mestre pela prioridade **`EXP 1A` MAX → `EXP 2` MIN → `EXP 1B` MAX** e mantém alinhada apenas a extremidade de repouso nos presets de destino (sem destruir o extremo de efeito do pedal):

```toml
[exp]
toe_side  = ["EXP 1A"]  # Atualiza apenas o MAX (ponta para baixo)
heel_side = ["EXP 2"]   # Atualiza apenas o MIN (calcanhar para baixo)
ignore    = ["EXP 1B"]  # Não mexe nos limites deste pedal durante o sync de blocos

```

---

### `[midi]` — Comunicação USB-MIDI

```toml
[midi]
port_hint = "GP-200"           # Nome (ou trecho) da porta MIDI
test_slot = "08-A"             # Slot padrão de teste do `gp200 upload` sem `--all`
chunk_delay = 0.06             # Pausa entre chunks SysEx (segundos)
patch_delay = 0.60             # Pausa entre presets (segundos)
pull_banks = [1, 2, 3, 4, 5, 64]
skip_upload = ["01-D", "04-D"] # Patches ignorados pelo `gp200 upload --all` (ainda são sincronizados normalmente!)
# clear_template = "~/Music/Valeton/empty_slot.prst"  # Opcional: template 1224B customizado para `--clear`

```

---

### `[overrides]` — Sobrescritas Pontuais

Modo híbrido opcional: permite ajustar `Patch Vol`, `FX Loop` ou parâmetros de blocos dos patches-fonte diretamente no `config.toml` sem editar os `.prst` originais. Use `gp200 sync --dump-masters` para gerar o esqueleto pronto.

```toml
[overrides]
enabled = false  # Mude para true para ativar

[overrides.fx_loop]
send = 95
return = 100

[overrides."01-A"]
patch_vol = 68
AMP = { Gain = 35, Vol = 50, Bass = 80, Mid = 30, Treble = 40 }
CAB = { user_ir = 20, LowCut = 40, HighCut = 9000 }

```

---

## 4. Receitas Práticas

### Ajustar a curva de EQ em todos os presets de uma vez

1. Edite as bandas em `[fixed_blocks.EQ]` no `config.toml`.
2. Rode `gp200 sync`.
3. Rode `gp200 summary --dir <output_dir> --format all` e confira o resultado no `.html`.

### Alterar o timbre de um canal inteiro (ex.: Canal C)

1. Edite apenas o preset mestre `01-C` na pedaleira/editor e salve o `.prst` em `presets_dir`.
2. Rode `gp200 sync` — todos os canais `C` dos bancos alvo (`02-C`, `03-C`, `04-C`) herdam automaticamente `DST`, `AMP`, `NR`, `CAB`, `Patch Vol` e `FX Loop`, mantendo seus próprios efeitos (`PRE`, `WAH`, `MOD`, `DLY`, `RVB`).

### Reorganizar fisicamente os footswitches sem perder cenas

1. Ative `[ctrl_remap]` com `enabled = true` e defina `moves = ["5 -> 1", "1 -> 6", "6 -> 5"]`.
2. Rode `gp200 sync` e confira os novos `CTRLs` no resumo HTML.
3. **Volte `enabled = false`** assim que adotar os arquivos gerados como sua nova base, para não girar os footswitches novamente no próximo sync.

### Adicionar o nome de um efeito que apareceu em hexadecimal (ex.: `002F`)

1. Abra `src/gp200/effects.py`.
2. Adicione uma entrada no dicionário `EFFECT_SPECS` com `(categoria, id): EffectSpec("Nome", (("Param1", 0), ("Param2", 1)))`.
3. Se algum parâmetro for do tipo liga/desliga (`0`/`1`), inclua o nome dele em `TOGGLE_PARAMS` no `src/gp200/summary.py`.

---

## 5. Fluxo Seguro Recomendado

1. **Sincronize offline:** rode `gp200 sync` e `gp200 summary --dir <output_dir> --format all`.
2. **Inspecione visualmente:** abra o `presets_summary.html` no navegador para validar cadeia, volumes, `CTRLs` e `EXPs`.
3. **Carregue na GP-200 com segurança:** importe os `.prst` de `output_dir` pelo **GP-200 Editor oficial** (um a um nos presets com automações complexas de `EXP`/`MOD`/`PRE`) ou, se testar o `gp200 upload --all`, mantenha os presets sensíveis listados em `midi.skip_upload` e faça backup antes.