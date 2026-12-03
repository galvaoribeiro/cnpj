# Plano: API de consulta de CNPJ (cobertura nacional)

> **Versão 2.** Principais mudanças em relação à versão anterior:
> - Fase 0 roda na VPS no Brasil (KVM 2), e não no Railway.
> - Disco dimensionado pelo pico da importação, com carga em fluxo e decisão KVM 2 × KVM 4 após medir.
> - Web service `NfeConsultaCadastro4` vira complemento com limite rígido; SINTEGRA estadual entra como reserva do CCC.
> - Sem `days`, a API responde só com a base guardada (não debita tempo real sem pedido explícito).
> - Resposta parcial volta como `200` com `parcial: true` (sai o `206`); tempo máximo de espera na fonte.
> - Cota dupla com débito por "foi à fonte e deu certo", chaves de API guardadas só com hash.
> - Lista de supressão (LGPD) no importador, backup separado do que não é reconstruível.
> - Consulta pela raiz sobe para a Fase 1; seção nova de decisões pendentes.

## 1. Objetivo
Criar um SaaS de consulta de CNPJ, no modelo da ReceitaWS em versão enxuta, aberto a qualquer público que precise desses dados (empresas, ERPs e software houses, contadores, e-commerces, fintechs, times de crédito e cadastro, desenvolvedores), com cobertura de todo o Brasil e diferencial em:
- Inscrição Estadual (IE) das 27 UFs, incluindo as que a CNPJ.ws não cobre (como toda a Região Norte);
- SUFRAMA (Zona Franca e áreas de livre comércio);
- Simples Nacional, SIMEI e regime tributário, sempre com a data da última leitura.

**Posicionamento:** o diferencial de IE vale contra a CNPJ.ws, mas a CNPJá já oferece IE pelo CCC. Confirmar quais UFs ela cobre; se cobrir as 27, o diferencial passa a ser preço, qualidade na Região Norte (CCC + SINTEGRA), SUFRAMA e o pacote com o Pesquisa GTIN.

Reaproveitar a estrutura do Pesquisa GTIN (repositório `galvaoribeiro/gtin`): login, organizações, cobrança pelo Stripe, controle de cota e API REST (ver ajustes necessários no item 4). Cobrança e nota fiscal de serviço (NFS-e) emitidas pela RM.

## 2. Fontes de dados
| Dado | Fonte | Forma |
|---|---|---|
| Cadastro CNPJ (razão social, endereço, CNAEs, situação, QSA, porte, capital) | Dados Abertos do CNPJ (Receita Federal, dados.gov.br, licença CC-BY) | Importação mensal (CSV latin-1, separador `;`, ~6,9 GB compactado) |
| Simples/MEI (mensal) | Arquivo `Simples` dos Dados Abertos | Importação mensal |
| Regime tributário (lucro real/presumido) | Arquivo de regimes/ECF da RFB | Importação anual (fase 2) |
| Inscrição Estadual | CCC (consulta pública no portal da SVRS) como fonte principal; SINTEGRA de cada UF como reserva onde o CCC tiver lacuna ou atraso | Consulta na hora + cache |
| Inscrição Estadual (complemento) | Web service `NfeConsultaCadastro4` com certificado A1, só nas UFs que oferecem o serviço | Consulta na hora + cache, com limite rígido |
| Simples do dia, SIMEI, IBS/CBS | Consulta de Optantes do Simples Nacional | Consulta na hora + cache |
| SUFRAMA | Consulta pública da SUFRAMA | Consulta na hora + cache |

Observações:
- CPF de sócios vem mascarado nos dados abertos.
- Os dados abertos não trazem IE, SUFRAMA nem alterações dentro do mês.
- **Licença CC-BY:** citar a Receita Federal como fonte na documentação e no rodapé/metadados das respostas.
- **CCC:** depende do que cada UF envia ao cadastro centralizado; lacunas e atraso variam por UF. Medir na Fase 0 comparando com o SINTEGRA estadual (prioridade: Região Norte).
- **`NfeConsultaCadastro4`:**
  - O serviço existe para o contribuinte verificar o cadastro dos seus parceiros, não para consultas em volume de terceiros. Uso repetitivo gera bloqueio por "consumo indevido" (rejeição 656). Conferir as regras no Manual de Orientação do Contribuinte.
  - Nem todas as UFs oferecem o serviço, e é uma chamada por UF.
  - Não usar o certificado principal da RM: avaliar um certificado (e CNPJ) separado, para que um bloqueio não afete a relação da empresa com as SEFAZ.

## 3. Modelo de produto
- **Duas camadas de consulta:**
  - *Base guardada (cache):* cadastro da base mensal e últimas leituras das fontes. Barata.
  - *Na hora (tempo real):* vai à fonte (CCC, SINTEGRA, Simples, SUFRAMA). Cara e com cota própria.
- **Tempo real só quando o cliente pede:**
  - Sem `days`, a resposta vem só da base guardada e nunca debita a cota de tempo real.
  - Com `days` (ou `maxAge`), se o dado guardado for mais velho que o pedido, consulta a fonte na hora. Sugestão para a documentação: `days=7`.
  - `days` vale só para os blocos de fontes (IE, Simples, SUFRAMA). O cadastro vem sempre da base mensal, com `atualizado_em` igual à data de referência da base.
- **Débito da cota de tempo real:** só quando a consulta foi de fato à fonte e deu certo. Não depende do código HTTP. Leitura do cache, falha da fonte ou resposta parcial não debitam.
- **`ufs=TODAS`:** pode significar até 27 consultas. Definir na Fase 0 se o débito é por UF consultada na fonte ou por chamada.
- **Tempo máximo de espera:** com captcha, uma consulta pode levar de 10 a 60 s. A API espera até um limite (ex.: 20 s, ajustar na Fase 0); passado isso, responde com o dado guardado marcado como parcial e continua a coleta em segundo plano, para a próxima chamada já encontrar o dado novo.
- **Fallback:** se a fonte falhar ou demorar, devolver o último dado guardado com a data da leitura, `parcial: true` e um aviso, sem debitar a cota de tempo real.
- **Todo bloco da resposta traz `atualizado_em`.**
- **Funcionar sem o tempo real:** captcha e layout dos portais mudam sem aviso. O produto precisa continuar útil só com a base guardada enquanto um coletor estiver fora do ar.
- **Cotas mensais não cumulativas**, separadas em `cache` e `tempo_real`, mais limite por minuto.
- **Planos (valores ilustrativos, definir após o teste de custos):**
  | Plano | Preço | Cache/mês | Tempo real/mês | Por minuto |
  |---|---|---|---|---|
  | Free | R$ 0 | 100 | 0 | 3 |
  | Entrada | a definir (referência: CNPJá R$ 50, ReceitaWS R$ 149) | 5.000 | 500 | 5 |
  | Pro | a definir | 50.000 | 5.000 | 10 |
- **Possível pacote combinado com o Pesquisa GTIN** (ver decisão sobre contas compartilhadas no item 9).

## 4. Arquitetura
- **Hospedagem:**
  - *Fase 0 em diante:* VPS Hostinger KVM 2 (8 GB RAM, 100 GB disco, datacenter no Brasil), pelo menos para os coletores. O objetivo da Fase 0 é medir o comportamento das fontes, e isso só vale se for medido do mesmo tipo de IP que a produção vai usar.
  - *Railway:* opcional, só para API/painel, se for conveniente. Os servidores ficam fora do Brasil (EUA/Europa/Ásia), e portais fazendários podem bloquear ou tratar diferente IPs estrangeiros; por isso os coletores não rodam lá.
  - *KVM 2 × KVM 4:* decidir após medir o tamanho real do banco na Fase 0 (ver "Banco e disco").
- **Portabilidade:** tudo em contêiner (Dockerfile) e configurado por variáveis de ambiente, para trocar de máquina ser só subir o mesmo contêiner, restaurar o banco e trocar o DNS.
- **Banco e disco:**
  - PostgreSQL normalizado. Índices por CNPJ completo e por raiz (8 caracteres).
  - **CNPJ alfanumérico já vale (desde julho de 2026):** CNPJ e raiz como texto em todas as tabelas e índices, validação com o novo cálculo do dígito verificador (formato `[A-Z0-9]{12}[0-9]{2}`).
  - **Tamanho:** a estimativa anterior de 20 a 40 GB parece otimista (dezenas de milhões de linhas em estabelecimentos, empresas, sócios e Simples, mais índices). Medir na Fase 0 carregando uma UF inteira e extrapolando.
  - **Pico da importação:** zips (~7 GB) + CSVs extraídos (dezenas de GB) + duas cópias das tabelas durante a troca podem passar de 100 GB. Para reduzir:
    - descompactar direto para o `COPY`, sem gravar o CSV em disco;
    - carregar só as colunas usadas pela API;
    - apagar os arquivos baixados após a carga.
  - **Dois schemas:**
    - `receita`: base mensal, reconstruível (pode ser baixada de novo).
    - `app`: contas, chaves, cobrança, uso, leituras de IE/Simples/SUFRAMA e log das fontes. É o ativo de verdade.
  - **Backup:** diário e fora da VPS, só do schema `app` (pequeno). A base `receita` não precisa de backup.
- **Módulos:**
  1. `importador`: baixa e carrega a base mensal da Receita (job mensal, carga em fluxo em tabela nova e troca ao final para não derrubar a API). Aplica a **lista de supressão** (LGPD) a cada carga, para que dados removidos não voltem no mês seguinte.
  2. `api`: endpoints REST, autenticação por token, cota e limite por minuto. Chaves de API guardadas **só como hash**, exibidas ao cliente uma única vez na criação.
  3. `coletores` (módulo isolado): um coletor por fonte (CCC, SINTEGRA por UF, Simples, SUFRAMA, `NfeConsultaCadastro4`). Toda saída para a internet passa por um cliente HTTP único e configurável, para ligar proxy depois sem mexer no resto. Limite por fonte configurável, com limite rígido no web service da NF-e.
  4. `fila`: fila de consultas na hora (ex.: Redis), com controle de ritmo por fonte, deduplicação (dois pedidos do mesmo CNPJ geram uma só ida à fonte) e continuação em segundo plano quando a API responde antes da fonte.
  5. `cache`: tabela de leituras por CNPJ e fonte, com data.
  6. `cobranca`: Stripe, cotas e NFS-e pela RM.
  7. `monitoramento`: taxa de sucesso e tempo por fonte, alerta quando uma fonte cair ou mudar captcha/layout, e página pública de status por fonte.
- **Ajustes ao reaproveitar o Pesquisa GTIN:**
  - A tecnologia serve: FastAPI, SQLAlchemy, Postgres, Redis e Stripe.
  - **Cota:** no GTIN é um contador único por organização e mês que conta qualquer resposta 2xx como sucesso (`app/core/usage.py`, tabela `organization_usage_monthly`). No CNPJ: dois contadores (`cache` e `tempo_real`), com débito pela regra do item 3, não pelo código HTTP.
  - **Contas:** decidir antes da Fase 1 entre copiar o código ou compartilhar login, organização e cliente Stripe com o GTIN (item 9).
- **Captcha:** integração com serviço pago de resolução de captcha, atrás de uma interface própria. É a parte mais frágil do sistema; medir custo e taxa de falha na Fase 0.
- **Proxy (fase 2):** só se houver bloqueio. Configurado no cliente HTTP dos coletores.

## 5. Endpoints (rascunho)
- `GET /v1/cnpj/{cnpj}` – cadastro + blocos já guardados (sem ir à fonte).
- `GET /v1/cnpj/{cnpj}?days=7` – idem, indo à fonte nos blocos mais velhos que 7 dias.
- `GET /v1/cnpj/{cnpj}/ie?ufs=ORIGEM|TODAS|RO,AM&days=7` – inscrições estaduais.
- `GET /v1/cnpj/{cnpj}/simples?days=7` – Simples, SIMEI e IBS/CBS.
- `GET /v1/cnpj/{cnpj}/suframa?days=7` – SUFRAMA (Fase 2).
- `GET /v1/cnpj-raiz/{raiz}` – estabelecimentos da mesma raiz (paginado).
- `GET /v1/conta/cota` – saldo das cotas.
- Suportar CNPJ alfanumérico (formato `[A-Z0-9]{12}[0-9]{2}`).
- Respostas:
  - `200` completo, ou parcial com `parcial: true` e `avisos` (dado guardado após falha ou demora da fonte). Não usar `206`, que é para requisições com `Range` e confunde clientes, proxies e SDKs.
  - `400` CNPJ inválido (formato ou dígito verificador).
  - `402` sem cota.
  - `429` limite por minuto.
- Exemplo de bloco parcial:
  ```json
  {
    "ie": {
      "parcial": true,
      "atualizado_em": "2026-11-20T14:03:00-03:00",
      "avisos": ["Fonte CCC não respondeu em 20 s; devolvido o último dado guardado."],
      "inscricoes": [ ... ]
    }
  }
  ```

## 6. Fases
**Fase 0 – Teste de viabilidade na KVM 2 (2 a 4 semanas)**
- Subir na KVM 2 um Postgres com uma amostra da base da Receita e a API com os coletores do CCC, do SINTEGRA (UFs da Região Norte primeiro), do Simples e da SUFRAMA.
- Carregar uma UF inteira para medir o tamanho real do banco e o pico de disco da importação, e extrapolar para a base completa.
- Rodar consultas em tempo real pela própria API sobre ~200 CNPJs distribuídos por todas as UFs, em ritmos crescentes (ex.: 1, 5, 10, 20 por minuto).
  - **Não queimar o IP de produção:** fazer os testes de rampa a partir de um IP descartável (outra VPS barata ou proxy) ou parar no primeiro sinal de bloqueio.
- Registrar em uma tabela de log, por fonte: horário, CNPJ, UF, resultado (ok, captcha, erro, bloqueio, não encontrado), tempo de resposta e código HTTP.
- Medir:
  - após quantas requisições (e em qual ritmo) cada fonte bloqueia;
  - quanto tempo o bloqueio dura até voltar a responder;
  - custo por captcha resolvido e taxa de falha;
  - tempo médio e p95 de cada consulta (para definir o tempo máximo de espera);
  - por UF, % de CNPJs com IE encontrada no CCC × no SINTEGRA (cobertura e atraso do CCC);
  - quais UFs oferecem `NfeConsultaCadastro4` e qual ritmo é seguro antes do "consumo indevido".
- Conferir a cobertura de IE da CNPJá (quais UFs).
- Saída: limite seguro por minuto por fonte, custo por consulta na hora, regra de débito de `ufs=TODAS`, tempo máximo de espera, decisão sobre proxy, decisão KVM 2 × KVM 4, para definir preço e cotas.

**Fase 1 – MVP**
- Decidir antes de começar: contas compartilhadas com o GTIN ou código copiado (item 9).
- Importador mensal da base completa (carga em fluxo, lista de supressão) + API de cadastro (cache).
- Consulta pela raiz (é só uma busca na base guardada).
- Coletor do CCC (com SINTEGRA de reserva) e do Simples, com fila, cache, tempo máximo de espera e fallback.
- Planos Free e Entrada, cota dupla, chaves com hash, Stripe, NFS-e.
- Backup diário do schema `app` fora da VPS; monitoramento e página de status por fonte.
- Documentação pública clara (mostrando `atualizado_em`, `days`, `parcial`, códigos de resposta, fonte e licença CC-BY).
- Não anunciar SUFRAMA no lançamento (só chega na Fase 2).

**Fase 2**
- SUFRAMA.
- Proxy com vários IPs, se o uso mostrar bloqueios.
- Regime tributário (ECF).
- Pacote combinado com o Pesquisa GTIN.

**Fase 3**
- Busca com filtros e listas (prospecção).
- Comprovante em PDF da consulta.

## 7. Cuidados
- **LGPD:** dados de sócios (QSA) exigem política de privacidade, encarregado (DPO) e canal de remoção de dados. Pedidos de remoção entram na lista de supressão aplicada pelo importador.
- **Termos de uso:** proibir revenda; informar que os dados vêm de fontes públicas com a data de leitura; citar a Receita Federal (CC-BY).
- **Rate limit das fontes:** CCC, SINTEGRA, Simples e SUFRAMA podem bloquear IPs ou mudar captcha/layout sem aviso; monitorar falhas por fonte e alertar.
- **Captcha em portais públicos:** o mercado faz, mas é zona cinzenta (termos de uso dos portais, risco de bloqueio e de imagem). Manter ritmo baixo e o produto útil sem o tempo real.
- **Certificado A1:** não usar o certificado principal da RM no `NfeConsultaCadastro4`; respeitar o limite de consumo.
- **NFS-e:** confirmar com o contador se o CNAE da RM e o código de serviço da NFS-e cobrem SaaS de dados, e o impacto no anexo do Simples.
- **Custos:** manter RAM e recursos baixos; sem reinícios automáticos agendados.

## 8. Referências
- Dados Abertos do CNPJ: https://dados.gov.br
- CCC (consulta pública): https://dfe-portal.svrs.rs.gov.br/nfe/ccc
- SINTEGRA (links para a consulta de cada UF): http://www.sintegra.gov.br
- Web services e Manual de Orientação do Contribuinte da NF-e: https://www.nfe.fazenda.gov.br/portal/webServices.aspx
- CNPJ alfanumérico: Instrução Normativa RFB nº 2.229/2024
- CNPJ.ws: https://docs.cnpj.ws/
- ReceitaWS: https://developers.receitaws.com.br/
- CNPJá (IE e CCC): https://cnpja.com/docs/data/state-registrations

## 9. Decisões pendentes
| Decisão | Quando | Opções |
|---|---|---|
| Contas com o GTIN | Antes da Fase 1 | Compartilhar login, organização e cliente Stripe (facilita o pacote) × copiar o código (duas bases de login e cobrança para manter) |
| Máquina de produção | Fim da Fase 0 | KVM 2 com importação enxuta × KVM 4 |
| Débito de `ufs=TODAS` | Fim da Fase 0 | Por UF consultada na fonte × por chamada |
| Certificado para `NfeConsultaCadastro4` | Fase 0 | Certificado separado × não usar o web service |
| Preço dos planos | Fim da Fase 0 | Com base no custo por consulta na hora e na cobertura medida |
