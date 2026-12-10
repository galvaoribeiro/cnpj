# Teste do web service de Consulta Cadastro (NF-e), UF por UF

Primeiro teste da Fase 0 (ver `docs/plano-api-cnpj.md`, item 2). Responde a duas perguntas:

1. **Rodada 1:** cada UF responde no endereço que o mapa do plano indica para ela?
2. **Rodada 2:** o endereço da SVRS responde também por UFs que não a usam (RO, PA, RJ…), por exemplo a partir do CCC?

São cerca de 36 consultas no total (15 na rodada 1 e 21 na rodada 2), com 5 segundos entre elas. As 12 UFs sem endereço conhecido não são enviadas na rodada 1, só na 2.

## Onde rodar
Em qualquer computador com internet no Brasil onde o certificado A1 esteja: o seu próprio computador serve, não precisa ser a KVM 2.

**O certificado não sai da sua máquina.** O script lê o `.pfx`, grava a chave numa pasta temporária com acesso só do seu usuário e apaga ao final. Não envie o `.pfx` nem a senha para ninguém, nem para o chat.

## Passo a passo

### 1. Instalar
Python 3.10 ou mais novo.

```bash
pip install -r requirements.txt
```

### 2. Escolher um CNPJ por UF
Copie `cnpjs_teste.exemplo.csv` para `cnpjs_teste.csv` e preencha a coluna `cnpj` com um estabelecimento que **com certeza tem IE ativa** naquela UF. Assim, um "não encontrado" significa que o serviço não cobre a UF, e não que a empresa não tem IE.

Dicas:
- Filiais de grandes redes de varejo, atacado ou distribuição costumam ter estabelecimento em quase todas as UFs.
- Para confirmar a IE antes, use a consulta pública do SINTEGRA da UF.
- Pode usar o CNPJ da sua própria empresa na UF dela.

O `cnpjs_teste.csv` e a pasta `resultados/` não vão para o git (ver `.gitignore`).

### 3. Conferir sem enviar nada
```bash
python teste_cadastro.py --simular
```
Mostra as consultas planejadas e um exemplo da mensagem.

### 4. Rodar o teste
```bash
python teste_cadastro.py --certificado /caminho/do/certificado.pfx
```
O script pede a senha do certificado. No Windows, use `py` no lugar de `python`.

Para testar só algumas UFs primeiro (recomendado: uma do mapa e uma sem serviço):
```bash
python teste_cadastro.py --certificado /caminho/do/certificado.pfx --ufs SP,RO
```

### 5. Se aparecer erro de TLS
Muitos servidores das SEFAZ usam certificados da ICP-Brasil, que não vêm na cadeia padrão do Python. Baixe o pacote com os certificados das ACs da ICP-Brasil no repositório do ITI (arquivo `ACcompactado.zip`, hoje em http://acraiz.icpbrasil.gov.br/credenciadas/CertificadosAC-ICP-Brasil/ACcompactado.zip; se o link mudar, procure "repositório ICP-Brasil" no site do ITI), descompacte numa pasta e rode:

```bash
python teste_cadastro.py --certificado /caminho/do/certificado.pfx --ca-icp /caminho/da/pasta-acs
```

Não desative a verificação de TLS.

## Opções
| Opção | Para que serve |
|---|---|
| `--ufs SP,RO` | Testar só essas UFs |
| `--rodada 1`, `--rodada 2` | Rodar só uma das rodadas (padrão: ambas) |
| `--intervalo 5` | Segundos entre consultas |
| `--timeout 30` | Segundos de espera por resposta |
| `--soap 1.2` ou `--soap 1.1` | Forçar a versão do SOAP (padrão: tenta 1.2 e, se não vier resposta válida, 1.1) |
| `--cnpjs arquivo.csv` | Outro arquivo de CNPJs |
| `--saida pasta` | Outra pasta de resultados |

A senha também pode vir da variável de ambiente `SENHA_CERTIFICADO`.

## Como ler o resultado
O script grava `resultados/resultado_<data>.csv` e as respostas brutas em `resultados/respostas_<data>/`, e mostra um resumo por UF.

| Interpretação | Significado |
|---|---|
| responde | `cStat` 111 ou 112: o serviço cobre a UF |
| não encontrou o CNPJ | O serviço respondeu, mas sem cadastro para esse CNPJ. Se a empresa tem IE na UF, o serviço não cobre a UF |
| solicitante não habilitado | `cStat` 257: o endereço atende a UF, mas o CNPJ do certificado não é emissor de NF-e |
| UF não atendida neste endereço | `cStat` 410: aquele endereço não responde pela UF |
| falha de schema | `cStat` 215: o servidor não aceitou o formato da mensagem. O script tenta de novo com o envelope embrulhado em `<consultaCadastro>` (coluna `soap` termina em `+consultaCadastro`) |
| recusou | Outro `cStat` de rejeição; ver `xMotivo` |
| erro SOAP / sem resposta válida | O endereço não aceitou a mensagem |
| falha de conexão | Endereço fora do ar, inexistente ou erro de TLS |
| consumo indevido (parar) | `cStat` 656: o script para sozinho. Espere pelo menos uma hora |

Se uma UF repetir a mesma IE várias vezes na resposta (o GO faz isso), a coluna `inscricoes` mostra cada IE uma vez só; `ocorrencias` mostra quantas vieram.

Os códigos devem ser conferidos no Manual de Orientação do Contribuinte da NF-e.

O CSV de resultado não contém o certificado nem a senha: pode ser compartilhado para análise e para atualizar o mapa do plano.
