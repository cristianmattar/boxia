# Próximas ideias

Funções pensadas para o dia a dia, em ordem de prioridade. As marcadas já estão no projeto.

## Feito

- [x] **Aviso de compromisso:** a placa toca e mostra o compromisso da agenda minutos antes de ele começar, mesmo sem conversa.
- [x] **Relógio de repouso útil:** clima e próximo compromisso na tela parada, com mostradores e fundos à escolha, inclusive uma foto.

## A fazer

- [ ] **Resumo da manhã:** ao primeiro "bom dia", ou num horário marcado, o robô diz o clima, os compromissos do dia e os lembretes.
- [ ] **Notas e lista de compras por voz:** "anota aí", "coloca leite na lista", com a lista na tela e guardada na ponte.
- [ ] **Memória de longo prazo:** fatos que o robô guarda entre as conversas (preferências, nomes, datas), com um comando para esquecer.
- [ ] **Rotinas:** uma frase dispara várias ações, como "boa noite" (alarme, tema escuro, tela apagada).
- [ ] **Modo foco:** timer de concentração com pausas, que silencia os avisos enquanto corre.
- [ ] **Criar compromissos na agenda:** exige login no Google (OAuth). Hoje a agenda é só leitura.
- [ ] **Tarefas do ClickUp:** ouvir as tarefas do dia e criar uma tarefa por voz.
- [ ] **Enviar para o celular:** mandar para o telefone o que foi dito ou pesquisado (lembrete, endereço, lista).
- [ ] **Casa conectada:** luzes e tomadas pelo Home Assistant.
- [ ] **Música e rádio:** tocar uma rádio da internet ou sons de ambiente.

## Melhorias no que já existe

- [ ] Ajustar por voz a antecedência do aviso de compromisso (hoje é `AGENDA_AVISO_MIN` no `.env`).
- [ ] Mais de uma foto de fundo, com troca automática.
- [ ] Varredura do projeto com o Pyright, para os avisos que o Pylance mostra no editor.
