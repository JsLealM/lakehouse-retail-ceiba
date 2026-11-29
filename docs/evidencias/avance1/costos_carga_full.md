| Corrida                                                   | Duración (s) | DPU-seg | DPU-horas | Costo aprox. (USD) |
| --------------------------------------------------------- | ------------ | ------- | --------- | ------------------ |
| extract_neon (prueba, tienda) FALLO                       | 94           | 189     | 0.0525    | 0.0231             |
| extract_neon (prueba, tienda)                             | 67           | 134     | 0.0372222 | 0.016377778        |
| extract_neon (full)                                       | 133          | 267     | 0.07417   | 0.0326333          |
| to_bronze full                                            | 110          | 221     | 0.06139   | 0.027011           |
| to_bronze lote_01                                         | 98           | 197     | 0.05472   | 0.0240778          |
| to_bronze lote_02                                         | 88           | 176     | 0.04889   | 0.02151            |
| to_bronze catalogos                                       | 74           | 149     | 0.04139   | 0.0182111          |
| **Total**                                                 | 664          | 1333    | 0.370278  | 0.16292            |
| **Total carga full (extract_neon (full)+to_bronze full)** | 243          | 488     | 0.135556  | 0.0596445          |


***DPU-horas = dpuSeg / 3600***

***Costo aprox. = DPU-horas × 0,44 USD***