# Benchmark (sonnet, 20261129-204601)

| Task | Setup | Pass | Tool calls | Wall time | Input tokens | Output tokens | Cost |
|---|---|---|---|---|---|---|---|
| report | pilot | yes | 3 | 18.1 s | 156,371 | 1,874 | $0.205 |
| report | codemode | yes | 1 | 9.1 s | 16,347 | 1,004 | $0.055 |
| markers | pilot | yes | 3 | 20.5 s | 170,784 | 1,904 | $0.094 |
| markers | codemode | yes | 3 | 15.8 s | 36,131 | 1,259 | $0.054 |
| colors | pilot | yes | 2 | 14.5 s | 126,440 | 942 | $0.083 |
| colors | codemode | yes | 2 | 14.7 s | 32,320 | 1,230 | $0.060 |
| tracks | pilot | yes | 2 | 7.8 s | 105,889 | 270 | $0.027 |
| tracks | codemode | yes | 2 | 9.2 s | 18,339 | 541 | $0.020 |
| longest | pilot | yes | 3 | 11.5 s | 123,593 | 1,163 | $0.073 |
| longest | codemode | yes | 3 | 13.7 s | 42,938 | 1,275 | $0.066 |
| **total** | pilot | 5/5 | 13 | 72 s | 683,077 | 6,153 | $0.482 |
| **total** | codemode | 5/5 | 11 | 62 s | 146,075 | 5,309 | $0.255 |
