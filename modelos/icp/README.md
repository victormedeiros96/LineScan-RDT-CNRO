# Modelos do ICP (pavimento rígido)

Este diretório contém os modelos e configurações usados na análise do pavimento
**rígido** (ICP, DNIT 062/2004-PRO):

- **Juntas / placa** — detector de juntas do rígido (`trinca-detector`, externo à
  imagem; configuração em `config.json`, chave `juntas`).
- **Patologias (`patologia_v1`)** — pipeline de dois estágios vendorizado:
  detector de 1 classe (`patologia`) + classificador do crop
  (`otherwise`/`panela`/`remendo`).

## Arquivos

```
modelos/icp/
├── config.json                       # configuração (ModelConfig) — juntas, catálogo e patologia
├── metadata.json                     # versão, métricas, parâmetros e checksums originais
├── yolo26n_patologia_v1.pt           # detector (classe única: patologia)
├── yolo26n_cls_patologia_v1.pt       # classificador (otherwise/panela/remendo)
├── NOTICE                            # origem, checksums e licença
└── docs/                             # documentação original do pacote
```

## Configuração (`config.json` → `patologia`)

| Campo | Valor | Uso |
| --- | --- | --- |
| `detector.arquivo` | `yolo26n_patologia_v1.pt` | pesos do detector |
| `detector.imgsz` | `1024` | resolução de entrada |
| `detector.conf` | `0.40` | limiar de confiança |
| `classificador.arquivo` | `yolo26n_cls_patologia_v1.pt` | pesos do classificador |
| `classificador.imgsz` | `224` | resolução do crop |
| `crop_pad` | `0.25` | crop = `max(w,h) * 1.5` |
| `ios_contain` / `area_ratio` | `0.5` / `0.6` | supressão de caixas aninhadas |

## Como carregar

```python
from src.services.model_loader import listar_modelos
from src.services.patologia_v1 import carregar_pipeline

icp = next(m for m in listar_modelos(modelos_dir) if m.tipo == "icp")
with carregar_pipeline(modelos_dir / "icp", icp.config.patologia) as pipe:
    deteccoes = pipe.predict(imagem_bgr)
```

O carregamento passa pelo `ModelManager` (lazy + refcount + TTL, RDT1-16); as
alças são liberadas em `close()`/context manager.

## Limitações

As mesmas do pacote original (ver `docs/modelo.md`): recall baixo para objetos
<0,1% da imagem, ambiguidade panela × remendo e filtro fraco de falso positivo
(`otherwise`). Uso previsto: **pré-rotulagem assistida com revisão humana**.
