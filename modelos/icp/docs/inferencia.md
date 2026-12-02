# Inferência — como funciona e como usar

## Pipeline

```
imagem (BGR, 2048²)
   │
   ├─ 1. detector YOLO26n (1 classe) → caixas + confiança
   │
   ├─ 2. supressão de aninhadas: remove caixa menor quando ≥50% dela está
   │     dentro de uma maior (evita "patologia dentro de patologia")
   │
   ├─ 3. crop por caixa: quadrado centrado, lado = 1,5× o maior lado
   │     (mesma regra da task 764), redimensionado para 224²
   │
   ├─ 4. classificador YOLO26n-cls → panela | remendo | otherwise
   │
   └─ 5. saída: CSV + imagem anotada (+ JSON de resumo)
```

## Parâmetros

| parâmetro | padrão | efeito |
|---|---|---|
| `--conf` | 0,40 | menor = mais recall, mais falso positivo |
| `--imgsz` | 1024 | resolução do detector |
| `--device` | `0` | `cpu`, `0`, `cuda:1`... |
| `--drop-otherwise` | desligado | descarta objetos classificados como não-patologia |
| `--no-suppress-contain` | desligado | mantém caixas aninhadas |
| `--no-annotate` | desligado | não grava imagens anotadas |

## Uso

```bash
# uma imagem
python -m patologia.cli --source exemplo.png --out saidas/exemplo

# pasta inteira, GPU 1, descartando não-patologia
python -m patologia.cli --source lote/ --out saidas/lote --device cuda:1 --drop-otherwise

# como biblioteca
python - <<'PY'
import cv2
from patologia import PatologiaPipeline
pipe = PatologiaPipeline(device="0")
img = cv2.imread("exemplo.png")
for d in pipe.predict(img):
    print(d.box, d.det_conf, d.label, d.cls_conf)
cv2.imwrite("anotado.png", pipe.annotate(img, pipe.predict(img)))
PY
```

## Saídas

`deteccoes.csv`:

```
image,x1,y1,x2,y2,det_conf,classe,cls_conf
task_663_...png,1251,231,1989,463,0.8505,remendo,0.94
```

- `det_conf` — confiança do detector (é patologia?);
- `classe` / `cls_conf` — tipo e confiança do classificador.

## Desempenho

- Detector: ~1,2 ms/imagem (2048² → 1024) na RTX 6000 Ada.
- Classificador: ~0,1 ms por objeto (224²).
- Pipeline completo: ~2–3 ms por imagem com poucos objetos (GPU), dominado por I/O.

## Boas práticas

1. Use `conf 0,40–0,50`. Abaixo de 0,30 o falso positivo cresce rápido.
2. Revise `otherwise` e baixa confiança (`cls_conf < 0,6`) antes de descartar.
3. Não use o classificador como filtro de falso positivo — o detector é quem controla isso.
4. Mantenha a mesma escala/domínio das imagens de treino (varredura de pavimento).
