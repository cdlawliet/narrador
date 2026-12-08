# Narrador — SRT sincronizado e texto corrido

Interface web que transforma legendas SRT em uma narração brasileira
sincronizada ou converte texto corrido em uma leitura contínua. O modo SRT
respeita os timestamps de cada legenda; o modo texto segue a pontuação e a
entonação natural da voz selecionada.

## Uso rápido no Windows

1. Confirme que o Python e o FFmpeg estão instalados e disponíveis no `PATH`.
2. Dê dois cliques em `iniciar.bat`.
3. No navegador, escolha o modo **SRT sincronizado** ou **Texto corrido**. No
   segundo modo, envie um `.txt` ou cole/digite o conteúdo diretamente.
4. Selecione a voz e clique em **Gerar narração**.
5. Ouça a prévia e baixe o MP3.

O modo SRT baixa `narration_synchronized.mp3`; o modo texto corrido baixa
`narration_continuous.mp3`.

Na primeira execução, o inicializador cria o ambiente virtual e instala as
dependências automaticamente. A síntese de voz requer acesso à internet.

## Execução manual

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe app.py
```

Acesse <http://127.0.0.1:5000>. Para iniciar sem abrir o navegador
automaticamente:

```powershell
$env:NARRADOR_OPEN_BROWSER = "0"
.\.venv\Scripts\python.exe app.py
```

## Deploy no Coolify

O projeto inclui `Dockerfile` e `docker-compose.yaml` prontos para produção.

1. No Coolify, crie um recurso a partir do repositório público
   `https://github.com/cdlawliet/narrador`.
2. Selecione o Build Pack **Docker Compose**.
3. Use a branch `main`, Base Directory `/` e Docker Compose Location
   `/docker-compose.yaml`.
4. Para um domínio próprio, configure o domínio do serviço `narrador` como
   `https://narrador.seudominio.com:8000`. O sufixo `:8000` indica a porta
   interna; o acesso público continua usando HTTPS normal.
5. Faça o deploy sem ativar **Raw Compose Deployment**.

O Compose não publica portas diretamente no servidor. O tráfego passa pelo
proxy do Coolify, e `SERVICE_FQDN_NARRADOR_8000` permite gerar um domínio
automaticamente quando o servidor possui wildcard configurado. O endpoint
`/health` é usado para verificar a saúde do contêiner.

Não é necessário configurar volume persistente: uploads, segmentos de voz e o
MP3 final são temporários e removidos após a resposta ao navegador.

Mantenha **uma única réplica**: o bloqueio de geração simultânea é local ao
processo. Para arquivos próximos do limite de 3 horas, disponibilize pelo menos
6 GB de RAM ao serviço e faça um teste com arquivos representativos antes de
abrir o domínio publicamente. O processamento atual monta a linha do tempo em
memória e arquivos extensos podem consumir recursos consideráveis.

Como a aplicação não possui autenticação, proteja o domínio com uma camada de
acesso externo caso ele não deva ficar disponível ao público.

## Limites da interface

- Arquivo SRT ou TXT de até 5 MB, codificado em UTF-8. O texto também pode ser
  colado ou digitado diretamente na interface.
- No modo SRT, linha do tempo de até 3 horas e até 10.000 blocos.
- Até 300.000 caracteres falados no modo SRT e 20.000 no modo texto corrido.
- Uma geração por vez no servidor local.

## Motores de voz

O seletor **Motor de voz** vale para SRT, TXT e texto digitado. Depois de
escolher uma voz, use **Testar voz** para ouvir uma amostra curta.
O Microsoft Edge funciona sem configuração de conta.

Em **Configurações**, selecione o provedor e informe os dados abaixo.
As credenciais ficam na memória da aba e são enviadas ao servidor do Narrador
durante cada geração. A aplicação as encaminha apenas ao provedor selecionado.
No Coolify, acesse por HTTPS. Cada chamada pode consumir a cota da conta.

- **Azure Speech** — chave e região do recurso Speech, por exemplo
  `brazilsouth`. Use [Keys and Endpoint no Azure](https://learn.microsoft.com/azure/ai-services/speech-service/overview).
- **Google Cloud** — ID do projeto com a Cloud Text-to-Speech API ativada e
  token temporário de `gcloud auth print-access-token`. Quando expirar,
  obtenha um novo token. Consulte a [autenticação do Google Cloud](https://docs.cloud.google.com/text-to-speech/docs/basics).
- **ElevenLabs** — chave de API com permissão de síntese e ID de uma voz da
  sua biblioteca em português brasileiro. Consulte a [documentação de síntese](https://elevenlabs.io/docs/api-reference/text-to-speech/convert/).
- **Piper** — voz Cadu local, sem credenciais. No Coolify, defina
  `INSTALL_PIPER=1` para o build e redeploy. No Windows, execute:

  ```powershell
  .\.venv\Scripts\python.exe -m pip install piper-tts==1.8.0
  .\.venv\Scripts\python.exe -m piper.download_voices --data-dir models/piper pt_BR-cadu-medium
  ```

  Reinicie o Narrador após instalar. O [Piper e os modelos têm licenças próprias](https://github.com/OHF-Voice/piper1-gpl/blob/main/docs/COMMERCIAL_USE.md).

## Sincronização do SRT

No SRT, cada fala começa no timestamp original e termina até o fim da legenda
ou o início da próxima fala, o que vier antes. Se necessário, a reprodução é
acelerada em até 2×, com o tom preservado. Se o texto ainda não couber, a
interface indica qual legenda precisa de mais tempo ou de um texto mais curto.

## Linha de comando

O gerador original continua disponível:

```powershell
.\.venv\Scripts\python.exe narrador.py input.srt
```
