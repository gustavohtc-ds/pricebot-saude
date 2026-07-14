<div align="center">
  <img src="docs/assets/pricebot-banner.svg" alt="PriceBot Saúde — comparação responsável de preços" width="100%">
</div>

<div align="center">

[![Testes](https://github.com/gustavohtc-ds/pricebot-saude/actions/workflows/tests.yml/badge.svg)](https://github.com/gustavohtc-ds/pricebot-saude/actions/workflows/tests.yml)
![Python](https://img.shields.io/badge/Python-3.10%2B-3776AB?logo=python&logoColor=white)
![Status](https://img.shields.io/badge/status-em%20desenvolvimento-0EA5E9)
![Coleta](https://img.shields.io/badge/coleta-responsável-14B8A6)

**Comparador de preços em Python para produtos odontológicos e hospitalares.**

[Visão geral](#visão-geral) · [Como funciona](#como-funciona) · [Começar](#primeiros-passos) · [Exemplos](#exemplos-de-uso) · [Testes](#testes)

</div>

## Visão geral

O PriceBot nasceu para tirar uma tarefa repetitiva da frente: consultar o mesmo item em várias lojas, conferir se as ofertas realmente correspondem ao produto procurado e organizar os resultados para análise.

Ele coleta apenas informações públicas, mantém cada loja isolada em seu próprio adaptador e não tenta contornar login, CAPTCHA ou bloqueios.

| Capacidade | Como o projeto resolve |
| --- | --- |
| Pesquisa em múltiplas lojas | Adaptadores independentes impedem que uma falha pare toda a execução |
| Validação do produto | Compara EAN, código, SKU, marca, modelo, embalagem e descrição |
| Fontes de dados | Prioriza API autorizada, dados estruturados e, por último, HTML público |
| Resultados reutilizáveis | Exporta JSON, CSV, XLSX e Markdown, além de manter histórico por item |
| Coleta conservadora | Interrompe o acesso diante de login, CAPTCHA, 401, 403, 429 ou bloqueios |

## Exemplo de resultado

O resumo em Markdown apresenta a melhor oferta compatível sem esconder divergências entre produtos:

| Produto | Loja | Classificação | Preço | Observação |
| --- | --- | --- | ---: | --- |
| Máscara cirúrgica tripla | Loja A | provável | R$ 18,90 | Caixa com 50 unidades |
| Luva de procedimento M | Loja B | exata | R$ 27,50 | EAN e embalagem confirmados |

> Os valores acima são apenas ilustrativos. Cada execução registra a fonte, a data da coleta e os campos realmente encontrados.

## Como funciona

<div align="center">
  <img src="docs/assets/pricebot-flow.svg" alt="Fluxo do PriceBot Saúde: pesquisa, fontes, validação e resultado" width="100%">
</div>

Cada loja é independente. Se uma delas estiver fora do ar ou mudar sua página, as demais continuam sendo consultadas.

### Estrutura do projeto

```text
config/      produtos e lojas cadastrados
pricebot/    regras de busca, comparação e exportação
scrapers/    integrações específicas e descoberta automática
tests/       testes unitários e respostas locais de exemplo
outputs/     arquivos gerados em cada execução (não versionados)
```

## Primeiros passos

### Requisitos

- Python 3.10 ou mais recente;
- nenhuma dependência externa para executar o núcleo do projeto.

Clone o repositório, entre na pasta e crie um ambiente virtual:

```powershell
git clone https://github.com/gustavohtc-ds/pricebot-saude.git
cd pricebot-saude
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -e .
```

Execute a pesquisa com os produtos e sites definidos em `config/`:

```powershell
pricebot
```

Também é possível rodar sem instalar o comando:

```powershell
python -m pricebot
```

### Arquivos gerados

- `outputs/comparison.json`: resultado completo, justificativas e falhas;
- `outputs/comparison.csv` e `outputs/comparison.xlsx`: dados tabulares;
- `outputs/comparison.md`: resumo das melhores ofertas;
- `outputs/historico/<item>.csv`: histórico acumulado por produto;
- `outputs/pricebot.log`: detalhes da execução.

## Exemplos de uso

<details>
<summary><strong>Pesquisar um item sem alterar o cadastro</strong></summary>

```powershell
pricebot `
  --item "Luva nitrílica M" `
  --terms "luva nitrílica m,luva de procedimento nitrílica média"
```

</details>

<details>
<summary><strong>Pesquisar somente um produto e uma loja cadastrados</strong></summary>

```powershell
pricebot --only-product mascara-cirurgica-tripla --only-site cremer
```

</details>

<details>
<summary><strong>Pesquisar uma categoria inteira</strong></summary>

```powershell
pricebot `
  --category-search "descartaveis>mascara" `
  --category-id mascaras-descartaveis `
  --only-site cremer `
  --output outputs/mascaras
```

</details>

<details>
<summary><strong>Fazer a inspeção inicial de um site público</strong></summary>

```powershell
pricebot --analyze-site https://loja.example --query "máscara descartável"
```

</details>

## Cadastros sem mexer no código

Os produtos ficam em `config/products.json` e os sites em `config/sites.json`. Também é possível criar registros pela linha de comando.

### Novo produto

```powershell
pricebot --add-product `
  --product-id mascara-ssplus `
  --item "Máscara cirúrgica tripla SSPlus" `
  --category "proteção" `
  --brand "SSPlus" `
  --package "Caixa com 50 unidades" `
  --terms "máscara tripla ssplus,máscara descartável ssplus"
```

### Novo site com descoberta automática

```powershell
pricebot --add-site `
  --site-id loja-auto `
  --site-name "Loja Auto" `
  --site-url "https://loja.example" `
  --site-integration structured_data
```

Um site pode permanecer com status `inactive` até que sua configuração esteja pronta.

## Como uma oferta é comparada

O menor preço nem sempre pertence ao mesmo produto. Por isso, o PriceBot avalia identificadores e detalhes comerciais antes de incluir uma oferta na comparação:

- **correspondência exata:** identificador confirmado e detalhes compatíveis;
- **correspondência provável:** nome e campos disponíveis apresentam boa consistência;
- **produto semelhante:** há relação com a busca, mas existe diferença relevante;
- **não encontrado:** a oferta não é compatível ou não há informação suficiente.

Produtos semelhantes aparecem identificados como tal e não são promovidos silenciosamente a produtos idênticos.

## Adicionando uma integração

Adaptadores específicos herdam de `PrioritizedSiteAdapter`. Implemente apenas as estratégias que o site realmente oferece:

```python
from pricebot.adapters import PrioritizedSiteAdapter


class NovoSiteAdapter(PrioritizedSiteAdapter):
    def search_structured_data(self, query):
        """Lê JSON-LD ou outro dado estruturado publicado pela loja."""
        return []

    def search_html(self, query):
        """Usa o HTML público quando não há uma fonte mais estruturada."""
        return []
```

Depois, registre o caminho `modulo:Classe` em `config/sites.json`. A prioridade permanece API autorizada, dados estruturados e HTML.

## Uso responsável

Este projeto foi desenhado para coleta conservadora. O cliente interrompe a consulta diante de login, CAPTCHA, HTTP 401/403/429 ou sinais de bloqueio. Não há mecanismo de evasão.

Antes de usar uma integração, confira os termos do site, sua política de acesso e a legislação aplicável. Ative `api_allowed` somente quando o uso daquela API estiver autorizado.

## Testes

```powershell
python -m unittest discover -s tests -v
```

Os testes usam páginas HTML e respostas JSON armazenadas em `tests/fixtures/`; eles não acessam lojas reais. A suíte cobre preços brasileiros, estoque, embalagem, descontos condicionais, mudanças de estrutura, dados ausentes e continuidade após falhas.

O workflow em `.github/workflows/tests.yml` executa a mesma suíte automaticamente no GitHub Actions para Python 3.10, 3.12 e 3.14.

## Estado do projeto

O PriceBot está em desenvolvimento ativo. Integrações com lojas podem exigir manutenção quando páginas ou APIs públicas mudam. Contribuições com testes, correções de parsing e melhorias na documentação são bem-vindas.
