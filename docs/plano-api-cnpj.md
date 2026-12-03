# Plano: API de consulta de CNPJ (cobertura nacional)

> **Versão 3.** Principais mudanças em relação à versão 2:
> - IE: o web service de Consulta Cadastro da NF-e, com certificado digital, passa a ser a fonte principal. O portal do CCC (login gov.br) sai da automação. O SINTEGRA fica para as UFs sem o web service.
> - O teste de stress dá lugar a uma coleta interna contínua, com ritmo que começa baixo e lista de prioridades.
> - Fila com prioridade: cada fonte tem um orçamento de ritmo; o tempo real passa na frente e a coleta usa o que sobra.
> - Levantamento de dados abertos estaduais e pedidos via Lei de Acesso à Informação (LAI), UF por UF.
> - Proxy não serve para multiplicar a coleta; o IP descartável só vale para fontes com captcha.
> - Notas sobre subir de KVM 2 para KVM 4 e configuração inicial do PostgreSQL.

## 1. Objetivo
Criar um SaaS de consulta de CNPJ, no modelo da ReceitaWS em versão enxuta, aberto a qualquer público que precise desses dados (empresas, ERPs e software houses, contadores, e-commerces, fintechs, times de crédito e cadastro, desenvolvedores), com cobertura de todo o Brasil e diferencial em:
- Inscrição Estadual (IE) das 27 UFs, incluindo as que a CNPJ.ws não cobre (como toda a Região Norte);
- SUFRAMA (Zona Franca e áreas de livre comércio);
- Simples Nacional, SIMEI e regime tributário, sempre com a data da última leitura.

**Posicionamento:** o diferencial de IE vale contra a CNPJ.ws, mas a CNPJá já oferece IE pelo CCC. Confirmar quais UFs ela cobre; se cobrir as 27, o diferencial passa a ser preço, qualidade na Região Norte (web service + SINTEGRA + coleta interna), SUFRAMA e o pacote com o Pesquisa GTIN.

Reaproveitar a estrutura do Pesquisa GTIN (repositório `galvaoribeiro/gtin`): login, organizações, cobrança pelo Stripe, controle de cota e API REST (ver ajustes necessários no item 4). Cobrança e nota fiscal de serviço (NFS-e) emitidas pela RM.

## 2. Fontes de dados
| Dado | Fonte | Forma |
|---|---|---|
| Cadastro CNPJ (razão social, endereço, CNAEs, situação, QSA, porte, capital) | Dados Abertos do CNPJ (Receita Federal, dados.gov.br, licença CC-BY) | Importação mensal (CSV latin-1, separador `;`, ~6,9 GB compactado) |
| Simples/MEI (mensal) | Arquivo `Simples` dos Dados Abertos | Importação mensal |
| Regime tributário (lucro real/presumido) | Arquivo de regimes/ECF da RFB | Importação anual (fase 2) |
| Inscrição Estadual (principal) | Web service de Consulta Cadastro da NF-e (`NfeConsultaCadastro4`), com certificado digital, nas UFs que oferecem o serviço | Consulta na hora + coleta interna + cache |
| Inscrição Estadual (reserva) | SINTEGRA de cada UF, só nas UFs sem o web service ou quando ele falhar | Consulta na hora + cache |
| Inscrição Estadual (em lote) | Dados abertos estaduais de contribuintes ou pedido via LAI, onde houver | Importação quando disponível |
| Simples do dia, SIMEI, IBS/CBS | Consulta de Optantes do Simples Nacional | Consulta na hora + cache |
| SUFRAMA | Consulta pública da SUFRAMA | Consulta na hora + cache |

Observações:
- CPF de sócios vem mascarado nos dados abertos.
- Os dados abertos não trazem IE, SUFRAMA nem alterações dentro do mês.
- **Licença CC-BY:** citar a Receita Federal como fonte na documentação e no rodapé/metadados das respostas.
- **Portal do CCC (tela de consulta pública):** segundo aviso da SVRS, exige login gov.br e filtro obrigatório por CNPJ ou IE. **Não automatizar.** A conta gov.br é ligada a uma pessoa (CPF); uso automatizado pode suspender a conta e afetar o acesso dessa pessoa ao e-CAC, ao IRPF e a outros serviços. Nunca usar conta pessoal nem de terceiros. O portal serve só para conferência manual.
- **Web service de Consulta Cadastro (`NfeConsultaCadastro4`):**
  - A SVRS indica esse serviço para consultas automatizadas: segundo o aviso, ele "pode ser acessado via certificado digital sem restrição de uso". O aviso é de cerca de outubro de 2025; confirmar no portal se a regra continua valendo.
  - Quem consulta é identificado pelo CNPJ do certificado usado na conexão, não pelo IP. Um bloqueio atinge o CNPJ do certificado, e IP descartável ou proxy não mudam nada.
  - Usar um certificado dedicado ao produto, não o certificado principal da RM.
  - Boas práticas para evitar "consumo indevido" (rejeição 656): não repetir a mesma consulta em sequência, respeitar os códigos de erro e esperar antes de tentar de novo, usar o cache.
  - Nem todas as UFs oferecem o serviço. Cada UF tem seu endpoint (próprio ou da SVRS), e é uma chamada por UF. Mapear na Fase 0.
- **Cobertura:** lacunas e atraso variam por UF. Medir na Fase 0 comparando web service × SINTEGRA (prioridade: Região Norte).

## 3. Modelo de produto
- **Duas camadas de consulta:**
  - *Base guardada (cache):* cadastro da base mensal, últimas leituras das fontes e o que a coleta interna já trouxe. Barata.
  - *Na hora (tempo real):* vai à fonte (web service da NF-e, SINTEGRA, Simples, SUFRAMA). Cara e com cota própria.
- **Tempo real só quando o cliente pede:**
  - Sem `days`, a resposta vem só da base guardada e nunca debita a cota de tempo real.
  - Com `days` (ou `maxAge`), se o dado guardado for mais velho que o pedido, consulta a fonte na hora. Sugestão para a documentação: `days=7`.
  - `days` vale só para os blocos de fontes (IE, Simples, SUFRAMA). O cadastro vem sempre da base mensal, com `atualizado_em` igual à data de referência da base.
- **Débito da cota de tempo real:** só quando a consulta foi de fato à fonte e deu certo. Não depende do código HTTP. Leitura do cache, falha da fonte ou resposta parcial não debitam.
- **`ufs=TODAS`:** pode significar até 27 chamadas ao web service. Definir na Fase 0 se o débito é por UF consultada na fonte ou por chamada.
- **Tempo máximo de espera:** fontes com captcha podem levar de 10 a 60 s; o web service deve ser mais rápido (medir). A API espera até um limite (ex.: 20 s, ajustar na Fase 0); passado isso, responde com o dado guardado marcado como parcial e continua a coleta em segundo plano, para a próxima chamada já encontrar o dado novo.
- **Fallback:** se a fonte falhar ou demorar, devolver o último dado guardado com a data da leitura, `parcial: true` e um aviso, sem debitar a cota de tempo real.
- **Todo bloco da resposta traz `atualizado_em`.** Como a IE muda pouco, um dado com alguns meses ainda tem valor, desde que a data esteja visível.
- **Funcionar sem o tempo real:** fontes mudam regras, captcha e layout sem aviso. O produto precisa continuar útil só com a base guardada enquanto um coletor estiver fora do ar.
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
  - *Fase 0 em diante:* VPS Hostinger KVM 2 (8 GB RAM, 100 GB disco, datacenter no Brasil), pelo menos para os coletores. O comportamento das fontes só vale se for medido do mesmo tipo de IP que a produção vai usar.
  - *Railway:* opcional, só para API/painel, se for conveniente. Os servidores ficam fora do Brasil (EUA/Europa/Ásia), e portais fazendários podem bloquear ou tratar diferente IPs estrangeiros; por isso os coletores não rodam lá.
  - *KVM 2 → KVM 4:* decidir após medir o tamanho real do banco na Fase 0. O painel da Hostinger deve permitir subir de plano na mesma VPS, mantendo dados e IP (só não permite voltar para um plano menor); confirmar com o suporte antes de contratar. Se não for possível, a portabilidade abaixo resolve a troca.
- **Portabilidade:** tudo em contêiner (Dockerfile) e configurado por variáveis de ambiente, para trocar de máquina ser só subir o mesmo contêiner, restaurar o banco e trocar o DNS.
- **Banco e disco:**
  - PostgreSQL na própria VPS (pelo `apt` ou em Docker junto com a API), normalizado. Índices por CNPJ completo e por raiz (8 caracteres).
  - Configuração inicial para 8 GB de RAM: `shared_buffers` em torno de 2 GB, `effective_cache_size` em torno de 5 a 6 GB, `maintenance_work_mem` mais alto só durante a importação (para criar os índices mais rápido).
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
  1. `importador`: baixa e carrega a base mensal da Receita (job mensal, carga em fluxo em tabela nova e troca ao final para não derrubar a API). Aplica a **lista de supressão** (LGPD) a cada carga, para que dados removidos não voltem no mês seguinte. Também importa listas estaduais de contribuintes obtidas por dados abertos ou LAI.
  2. `api`: endpoints REST, autenticação por token, cota e limite por minuto. Chaves de API guardadas **só como hash**, exibidas ao cliente uma única vez na criação.
  3. `coletores` (módulo isolado): um coletor por fonte (web service de Consulta Cadastro por UF, SINTEGRA por UF, Simples, SUFRAMA). Toda saída para a internet passa por um cliente HTTP único e configurável, que permite escolher proxy por fonte e por tipo de tráfego sem mexer no resto.
  4. `fila`: fila com prioridade (ex.: Redis), detalhada abaixo.
  5. `coleta_interna`: coleta contínua de IE em segundo plano, detalhada abaixo.
  6. `cache`: tabela de leituras por CNPJ e fonte, com data.
  7. `cobranca`: Stripe, cotas e NFS-e pela RM.
  8. `monitoramento`: taxa de sucesso e tempo por fonte, alerta quando uma fonte cair ou mudar regras, captcha ou layout, e página pública de status por fonte.
- **Fila com prioridade e orçamento por fonte:**
  - Cada fonte tem um ritmo sustentável, medido na Fase 0 (ex.: 2 consultas por minuto numa fonte com captcha).
  - O tempo real dos clientes tem prioridade e uma parte reservada desse ritmo. A coleta interna usa só a capacidade que sobra: de madrugada usa tudo; quando chega um cliente, ele passa na frente.
  - Deduplicação (dois pedidos do mesmo CNPJ geram uma só ida à fonte) e continuação em segundo plano quando a API responde antes da fonte.
  - Funciona com um único IP; não depende de proxy.
- **Coleta interna de IE:**
  - Roda sem parar, dentro do orçamento de cada fonte. Começa na Fase 0 e substitui o teste de stress: o ritmo começa baixo e sobe aos poucos.
  - Ordem de prioridade:
    1. estabelecimentos ativos com CNAE de comércio, indústria e transporte (os que costumam ter IE);
    2. Região Norte e área da SUFRAMA;
    3. depois do lançamento, CNPJs mais consultados pelos clientes e de clientes potenciais.
  - Escala: a 2 consultas por minuto, uma fonte com captcha rende cerca de 2.900 por dia (~1 milhão por ano). O web service pode permitir bem mais; medir na Fase 0. O universo real com IE é bem menor que os mais de 20 milhões de estabelecimentos ativos (MEIs de serviço, por exemplo, não têm IE).
  - O cache também cresce com as consultas dos clientes, que se concentram em empresas que emitem nota.
- **Levantamento em lote por UF:** algumas UFs publicam o cadastro de contribuintes como dados abertos. Para as outras, pedir via LAI, já que IE e situação cadastral são públicas. Começar pela Região Norte. Uma resposta positiva pode valer mais que meses de coleta.
- **Ajustes ao reaproveitar o Pesquisa GTIN:**
  - A tecnologia serve: FastAPI, SQLAlchemy, Postgres, Redis e Stripe.
  - **Cota:** no GTIN é um contador único por organização e mês que conta qualquer resposta 2xx como sucesso (`app/core/usage.py`, tabela `organization_usage_monthly`). No CNPJ: dois contadores (`cache` e `tempo_real`), com débito pela regra do item 3, não pelo código HTTP.
  - **Contas:** decidir antes da Fase 1 entre copiar o código ou compartilhar login, organização e cliente Stripe com o GTIN (item 9).
- **Captcha:** integração com serviço pago de resolução de captcha, atrás de uma interface própria, só para as fontes que exigem (SINTEGRA, Simples, SUFRAMA). É a parte mais frágil do sistema; medir custo e taxa de falha na Fase 0.
- **Proxy (fase 2):**
  - Só se a consulta na hora dos clientes for bloqueada mesmo com volume normal. Poucos IPs, para dar estabilidade.
  - **Não usar para multiplicar a coleta** além do ritmo que cada fonte aceita. Isso seria contornar o limite do portal, tende a endurecer as regras para todos (captcha mais difícil, login, bloqueio de faixas de datacenter) e expõe a RM. Também multiplica o custo de captcha.
  - No web service da NF-e, proxy não muda nada: a identificação é pelo certificado.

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
      "avisos": ["Consulta Cadastro da UF PA não respondeu em 20 s; devolvido o último dado guardado."],
      "inscricoes": [ ... ]
    }
  }
  ```

## 6. Fases
**Fase 0 – Teste de viabilidade na KVM 2 (2 a 4 semanas)**
- **Primeiro, o web service de Consulta Cadastro:**
  - confirmar no portal da SVRS as regras atuais de acesso (certificado digital, "sem restrição de uso");
  - contratar o certificado dedicado ao produto;
  - mapear UF a UF se o serviço existe, qual endpoint atende (próprio ou SVRS) e se responde com esse certificado.
- Subir na KVM 2 um Postgres com uma amostra da base da Receita e a API com os coletores do web service, do SINTEGRA (só nas UFs sem o web service; Região Norte primeiro), do Simples e da SUFRAMA.
- Carregar uma UF inteira para medir o tamanho real do banco e o pico de disco da importação, e extrapolar para a base completa.
- **Iniciar a coleta interna contínua** no lugar do teste de stress:
  - começar bem devagar (ex.: 1 consulta a cada 30 a 60 s por fonte) e subir aos poucos;
  - parar de subir no primeiro sinal de problema: erro 429, captcha mais difícil, lentidão, respostas vazias ou rejeição 656;
  - o objetivo é achar o ritmo sustentável, não o ponto de quebra.
- **IP descartável, só para fontes com captcha** (SINTEGRA, Simples, SUFRAMA), enquanto o ritmo estiver subindo: uma VPS barata no Brasil, contratada por um mês, e um túnel SOCKS da KVM 2 até ela (ex.: `ssh -N -D 1080 usuario@ip-da-vps`), com o coletor apontando para `socks5://127.0.0.1:1080`. Se houver bloqueio, ele fica nessa VPS. Não se aplica ao web service, que identifica pelo certificado.
- Registrar em uma tabela de log, por fonte: horário, CNPJ, UF, resultado (ok, captcha, erro, bloqueio, rejeição, não encontrado), tempo de resposta e código HTTP.
- Medir:
  - ritmo sustentável de cada fonte;
  - quando houver bloqueio, quanto tempo dura até voltar a responder;
  - custo por captcha resolvido e taxa de falha;
  - tempo médio e p95 de cada consulta (para definir o tempo máximo de espera);
  - por UF, % de CNPJs com IE encontrada no web service × no SINTEGRA;
  - taxa de "não encontrado" por grupo de CNAE (tamanho real do universo com IE).
- **Levantar UF por UF** dados abertos de contribuintes e enviar pedidos via LAI, começando pela Região Norte.
- Conferir a cobertura de IE da CNPJá (quais UFs).
- Saída: ritmo sustentável por fonte, orçamento de tempo real × coleta, custo por consulta na hora, universo real com IE e plano de coleta, regra de débito de `ufs=TODAS`, tempo máximo de espera, decisão KVM 2 × KVM 4, para definir preço e cotas.

**Fase 1 – MVP**
- Decidir antes de começar: contas compartilhadas com o GTIN ou código copiado (item 9).
- Importador mensal da base completa (carga em fluxo, lista de supressão) + API de cadastro (cache).
- Consulta pela raiz (é só uma busca na base guardada).
- Coletor do web service de Consulta Cadastro (com SINTEGRA nas UFs sem o serviço) e do Simples, com fila com prioridade, coleta interna contínua, cache, tempo máximo de espera e fallback.
- Importação das listas estaduais obtidas por dados abertos ou LAI, onde houver.
- Planos Free e Entrada, cota dupla, chaves com hash, Stripe, NFS-e.
- Backup diário do schema `app` fora da VPS; monitoramento e página de status por fonte.
- Documentação pública clara (mostrando `atualizado_em`, `days`, `parcial`, códigos de resposta, fonte e licença CC-BY).
- Não anunciar SUFRAMA no lançamento (só chega na Fase 2).

**Fase 2**
- SUFRAMA.
- Proxy com poucos IPs, só se a consulta na hora dos clientes for bloqueada com volume normal (não para multiplicar a coleta).
- Regime tributário (ECF).
- Pacote combinado com o Pesquisa GTIN.

**Fase 3**
- Busca com filtros e listas (prospecção).
- Comprovante em PDF da consulta.

## 7. Cuidados
- **LGPD:** dados de sócios (QSA) exigem política de privacidade, encarregado (DPO) e canal de remoção de dados. Pedidos de remoção entram na lista de supressão aplicada pelo importador.
- **Termos de uso:** proibir revenda; informar que os dados vêm de fontes públicas com a data de leitura; citar a Receita Federal (CC-BY).
- **Ritmo das fontes:** SINTEGRA, Simples e SUFRAMA podem bloquear IPs ou mudar captcha/layout sem aviso; o web service pode rejeitar por consumo indevido. Monitorar falhas por fonte e alertar.
- **Captcha em portais públicos:** o mercado faz, mas é zona cinzenta (termos de uso dos portais, risco de bloqueio e de imagem). Manter ritmo baixo e o produto útil sem o tempo real.
- **Conta gov.br:** nunca automatizar consultas com conta gov.br pessoal ou de terceiros.
- **Certificado digital:** usar um certificado dedicado ao produto no web service; o CNPJ dele é identificado em toda consulta. Não usar o certificado principal da RM.
- **Proxy:** não usar para contornar o ritmo que as fontes aceitam.
- **NFS-e:** confirmar com o contador se o CNAE da RM e o código de serviço da NFS-e cobrem SaaS de dados, e o impacto no anexo do Simples.
- **Custos:** manter RAM e recursos baixos; sem reinícios automáticos agendados.

## 8. Referências
- Dados Abertos do CNPJ: https://dados.gov.br
- CCC (consulta pública): https://dfe-portal.svrs.rs.gov.br/nfe/ccc
- Aviso da SVRS sobre acesso por certificado digital e gov.br: https://dfe-portal.svrs.rs.gov.br/NFE/Avisos/130
- SEFAZ-ES, web service de Consulta Cadastro (identificação pelo CNPJ do certificado): https://sefaz.es.gov.br/ws-consulta-cadastro
- Web services e Manual de Orientação do Contribuinte da NF-e: https://www.nfe.fazenda.gov.br/portal/webServices.aspx
- SINTEGRA (links para a consulta de cada UF): http://www.sintegra.gov.br
- Lei de Acesso à Informação: Lei nº 12.527/2011
- CNPJ alfanumérico: Instrução Normativa RFB nº 2.229/2024
- CNPJ.ws: https://docs.cnpj.ws/
- ReceitaWS: https://developers.receitaws.com.br/
- CNPJá (IE e CCC): https://cnpja.com/docs/data/state-registrations

## 9. Decisões pendentes
| Decisão | Quando | Opções |
|---|---|---|
| Contas com o GTIN | Antes da Fase 1 | Compartilhar login, organização e cliente Stripe (facilita o pacote) × copiar o código (duas bases de login e cobrança para manter) |
| Certificado do web service | Início da Fase 0 | Certificado dedicado ao produto × certificado principal da RM (não recomendado) |
| Máquina de produção | Fim da Fase 0 | KVM 2 com importação enxuta × KVM 4 (subir de plano no painel; confirmar com o suporte) |
| Orçamento por fonte | Fim da Fase 0 | Parte reservada ao tempo real × parte da coleta interna |
| Débito de `ufs=TODAS` | Fim da Fase 0 | Por UF consultada na fonte × por chamada |
| Preço dos planos | Fim da Fase 0 | Com base no custo por consulta na hora e na cobertura medida |
