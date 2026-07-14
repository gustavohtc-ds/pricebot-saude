# PriceBot Saúde

Comparador de preços em Python para produtos odontológicos e hospitalares.

O PriceBot nasceu para tirar uma tarefa repetitiva da frente: consultar o mesmo item em várias lojas, conferir se as ofertas realmente correspondem ao produto procurado e organizar os resultados para análise. Ele coleta apenas informações públicas, mantém cada loja isolada em seu próprio adaptador e não tenta contornar login, CAPTCHA ou bloqueios.

## O que ele faz

- pesquisa produtos cadastrados ou itens informados pela linha de comando;
- consulta APIs autorizadas, dados estruturados e HTML público, nessa ordem;
- compara EAN, código, SKU, marca, modelo, embalagem e descrição;
- separa correspondências exatas, prováveis e produtos apenas semelhantes;
- exporta os resultados em JSON, CSV, XLSX e Markdown;
- mantém um histórico cumulativo por item;
- continua a pesquisa nas outras lojas quando uma integração falha.

## Como o projeto funciona

```text
config/      produtos e lojas cadastrados
pricebot/    regras de busca, comparação e exportação
scrapers/    integrações específicas e descoberta automática
tests/       testes unitários e respostas locais de exemplo
outputs/     arquivos gerados em cada execução (não versionados)
```

O fluxo principal é simples:

```text
produto → lojas ativas → coleta segura → validação da oferta → comparação → arquivos de saída
```

Cada loja é independente. Se uma delas estiver fora do ar ou mudar sua página, as demais continuam sendo consultadas.

## Requisitos

- Python 3.10 ou mais recente;
- nenhuma dependência externa para executar o núcleo do projeto.

## Primeiros passos

Clone o repositório, entre na pasta e crie um ambiente virtual:

```powershell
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

Os principais arquivos são gravados em `outputs/`:

- `comparison.json`: resultado completo, justificativas e falhas;
- `comparison.csv` e `comparison.xlsx`: dados tabulares;
- `comparison.md`: resumo das melhores ofertas;
- `historico/<item>.csv`: histórico acumulado de cada produto;
- `pricebot.log`: detalhes da execução.

## Exemplos de uso

Pesquisar um item sem alterar o cadastro:

```powershell
pricebot `
  --item "Luva nitrílica M" `
  --terms "luva nitrílica m,luva de procedimento nitrílica média"
```

Pesquisar somente um produto e uma loja já cadastrados:

```powershell
pricebot --only-product mascara-cirurgica-tripla --only-site cremer
```

Pesquisar todos os itens encontrados em uma categoria:

```powershell
pricebot `
  --category-search "descartaveis>mascara" `
  --category-id mascaras-descartaveis `
  --only-site cremer `
  --output outputs/mascaras
```

Fazer uma inspeção inicial de um site público:

```powershell
pricebot --analyze-site https://loja.example --query "máscara descartável"
```

## Cadastros sem mexer no código

Os produtos ficam em `config/products.json` e os sites em `config/sites.json`. Também é possível criar registros pela linha de comando.

Novo produto:

```powershell
pricebot --add-product `
  --product-id mascara-ssplus `
  --item "Máscara cirúrgica tripla SSPlus" `
  --category "proteção" `
  --brand "SSPlus" `
  --package "Caixa com 50 unidades" `
  --terms "máscara tripla ssplus,máscara descartável ssplus"
```

Novo site com descoberta automática:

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

## Estado do projeto

O PriceBot está em desenvolvimento ativo. Integrações com lojas podem exigir manutenção quando páginas ou APIs públicas mudam. Contribuições com testes, correções de parsing e melhorias na documentação são bem-vindas.
