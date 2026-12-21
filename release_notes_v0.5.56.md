## Correção de sobreposição no reajuste de preço

### O que foi corrigido

- **Tela de reajuste de preço**: corrigido sobreposição e alinhamento quebrado no módulo de configurações
- **CampoCombo** agora tem `setMinimumWidth(80)` consistente com `CampoValor`, eliminando sobreposição de rótulos e campos
- Layout do painel de parâmetros usa `grade_campos()` + `dispor_campos()` para distribuição uniforme em 2 colunas
- Resumo dos critérios agora exibe dinamicamente o critério e tipo selecionados

### Testes de validação
- 614 testes desktop passando, 4 xfailed
- 557 testes backend passando
- ruff check --fix aplicado sem erros nos arquivos alterados

### Instalador
`PrintGest-Setup-0.5.56.exe` (58.5 MB)
