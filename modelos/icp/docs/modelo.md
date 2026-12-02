# Modelos — arquitetura, dados e métricas

## Detector (`weights/yolo26n_patologia_v1.pt`)

| item | valor |
|---|---|
| arquitetura | YOLO26n, detecção (bbox), 1 classe `patologia` |
| entrada | 1024×1024 (imagens de 2048² reduzidas 2×) |
| parâmetros | 2,53 M |
| GFLOPs | 5,4 |
| latência | ~1,2 ms/imagem (RTX 6000 Ada, FP32) |
| limiar padrão | conf 0,40 · NMS IoU 0,50 |
| pós-processo | supressão de caixas aninhadas (≥50% dentro de uma maior) |

Treino: 1.411 imagens / 2.390 objetos (dataset base + tasks do Mateus), val fixo de
124 imagens / 210 objetos (tasks 663/664/667).

| métrica (val) | valor |
|---|---|
| box mAP50 | 0,889 |
| box mAP50-95 | 0,668 |
| F1 @0,40 | 0,838 (P 0,815 · R 0,862) |
| F1 @0,50 | 0,844 (P 0,850 · R 0,838) |
| F1 @0,40 com supressão de aninhados | 0,839 (P 0,849 · R 0,829) |

Recall por tamanho da patologia (conf 0,40):

| área | recall |
|---|---|
| >1% da imagem | 98% |
| 0,3–1% | 92% |
| 0,1–0,3% | 84% |
| <0,1% (≲65 px) | 31% |

## Classificador (`weights/yolo26n_cls_patologia_v1.pt`)

| item | valor |
|---|---|
| arquitetura | YOLO26n-cls, 3 classes |
| entrada | 224×224 (crop 1,5× o maior lado da caixa) |
| parâmetros | 1,53 M |
| GFLOPs | 3,2 |
| top1 (val) | 0,839 |

| classe | P | R | F1 |
|---|---|---|---|
| remendo | 0,863 | 0,945 | 0,902 |
| panela | 0,840 | 0,488 | 0,618 |
| otherwise | 0,731 | 0,691 | 0,710 |

Ponta a ponta no val (detector 0,40 + classificador): **91,4%** de acerto de tipo nos
verdadeiros positivos (remendo 94,4%; panela 50%).

## Comparação de arquiteturas (mesmo val, detecção)

| modelo | F1 | mAP50-95 | params | latência |
|---|---|---|---|---|
| **YOLO26n det** | **0,844** | **0,668** | **2,5 M** | **1,2 ms** |
| YOLO26n-seg | 0,834 | 0,649 | 2,7 M | 1,6 ms |
| RF-DETR Nano | 0,805 | 0,670 | 31,5 M | 16,2 ms |
| RT-DETR-L | 0,783 | 0,640 | 32,8 M | 2,7 ms |

## Limitações

1. **Objetos <0,1%**: recall 31% — limite de resolução; 2048 e tiles não resolveram.
2. **Domínio**: varredura de pavimento rígido; validar antes de outra câmera/escala.
3. **Tipo panela**: metade das panelas é classificada como remendo (ambiguidade real).
4. **Não filtra falso positivo**: o `otherwise` pega só ~6% dos FP do detector.
