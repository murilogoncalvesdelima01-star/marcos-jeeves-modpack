# Marcos Jeeves Edition

Modpack do server **Marcos Jeeves** (Minecraft 26.2, Fabric).

## Pra instalar

Baixa o **Instalador Marcos Jeeves Edition.exe** na página de [Releases](../../releases/latest) e abre.

O instalador funciona com:
- Prism Launcher
- o launcher oficial
- TLauncher, SKLauncher e Legacy
- um arquivo `.mrpack`, pra Modrinth, Dawn e ATLauncher
- qualquer outra pasta que você escolher

Pra atualizar, é só abrir o instalador de novo: ele baixa só o que mudou.

## Como funciona

- `manifest.json` é a lista de tudo que vai no modpack. Pra cada arquivo, ela guarda o sha1 e de onde baixar.
- Os mods que existem no Modrinth são baixados direto de lá.
- Os outros arquivos (alguns mods, as configs e o resource pack do Marcos Jeeves) ficam no release `arquivos`. Cada um tem como nome o sha1 do próprio conteúdo.

## Pra publicar uma atualização (só o Murilo)

1. Mexe na instância "Marcos Jeeves" do Prism: adiciona ou tira mods, muda configs.
2. Fecha o Minecraft.
3. Clica duas vezes em `Publicar atualização.bat`.
