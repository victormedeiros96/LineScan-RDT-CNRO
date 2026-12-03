# Patologias em pavimento — o que o modelo detecta

## Contexto

As imagens são de pavimento rígido (placas de concreto), capturadas em varredura
(linha) e recortadas em imagens quadradas de 2048×2048. O modelo procura **patologias
superficiais** — defeitos visíveis na superfície — sem medir profundidade, severidade
ou extensão real.

## Classes de patologia usadas na anotação

| classe | o que é | observação |
|---|---|---|
| **panela** | cavidade/depressão na superfície (buraco) | objeto pequeno, ~0,15% da imagem |
| **remendo** | área reparada (tapa-buraco / patch) | geralmente maior e mais alongado |
| **trinca isolada** | fissura única, contínua | **não** é detectada por este modelo; a classe `trinca` do `trinca-detector` (juntas) alimenta a pré-marcação T7 (RDT1-74) |
| **couro de jacaré** | fissuração em malha (alligator cracking) | idem, fora deste modelo |
| **junta de dilatação** | junta entre placas | tratada em subprojeto separado (máscara fina) |

## Formulação do modelo

O detector foi treinado com **classe única `patologia`**: ele responde "aqui há um
defeito", sem decidir o tipo. O tipo é decidido em um segundo estágio, no crop:

| classe do crop | significado |
|---|---|
| `panela` | o crop contém uma panela |
| `remendo` | o crop contém um remendo |
| `otherwise` | o crop **não** é uma patologia (textura, mancha, junta, artefato) |

`embassado - revisar` (anotação ambígua) foi fundido em `otherwise` na versão 1.0,
porque separá-lo piorava o filtro de falso positivo.

## Por que detectar e classificar em dois estágios

Separar as classes no mesmo modelo piorava a classe rara (panela) por causa do
desbalanceamento e da fronteira ambígua com remendo. Com uma classe única, o detector
otimiza recall ("não perder defeito") e o classificador resolve o tipo no recorte,
onde o objeto ocupa a imagem inteira.

## Cuidados de rótulo (importante)

- **Panela × remendo é ambíguo**: 13% dos crops da task 764 tinham os dois labels;
  diferentes anotadores usam critérios de tamanho distintos (medianas de área 0,15% vs
  0,29%).
- O modelo **não substitui inspeção** em casos limítrofes; `otherwise` e baixa
  confiança devem ir para revisão.
- A definição operacional de cada classe deve ser mantida igual entre treino e uso.
