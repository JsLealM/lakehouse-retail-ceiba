| Corrida                       | Duración (s) | DPU-seg | DPU-horas | Costo aprox. (USD) |
| ----------------------------- | ------------ | ------- | --------- | ------------------ |
| extract_neon (prueba, tienda) | 67           | 134     | 0.0186111 | 0.008188884        |
| extract_neon (full)           | 133          | 267     | 0.22167   | 0.0975348          |
| to_bronze full                | 110          | 221     | 0.18333   | 0.080652           |
| to_bronze lote_01             | 98           | 197     | 0.16333   | 0.071852           |
| to_bronze lote_02             | 88           | 176     | 0.14666   | 0.06453            |
| to_bronze catalogos           | 74           | 149     | 0.12333   | 0.0542652          |
| **Total**                     | 570          | 1144    | 0.856931  | 0.37705            |


***DPU-horas = dpuSeg / 3600***

***Costo aprox. = DPU-horas × 0,44 USD***