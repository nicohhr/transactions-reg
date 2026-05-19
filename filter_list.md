# Objetivo
    - Criar um marcador chamado: transactions
    - Criar filtros para que os e-mails dos bancos recebam esse marcador automaticamente
    - Opcional: tirar esses e-mails da Caixa de entrada

    1. Criar o marcador
    - Abra o Gmail
    - Clique na engrenagem no canto superior direito
    - Clique em Ver todas as configurações
    - Abra a aba Marcadores
    - Role a página até encontrar a seção de marcadores
    - Clique em Criar novo marcador
    - Nome do marcador: transactions
    - Clique em Criar

    2. Abrir a criação de filtro
    - Volte para a tela principal do Gmail
    - Na barra de pesquisa no topo, clique no ícone de Mostrar opções de pesquisa
    - Preencha os campos do filtro
    - Clique em Criar filtro
    - Na tela seguinte:
      - marque Aplicar o marcador
      - selecione transactions
      - opcional: marque Ignorar a Caixa de entrada (Arquivá-la)
      - opcional: marque Também aplicar o filtro às conversas correspondentes
    - Clique em Criar filtro

    Repita isso para cada regra abaixo.

    3. Filtros para criar

    A. Compra MACH
    Preencha assim:
    - De:
      contacto@mail.machbank.cl
    - Assunto:
      Tu compra con MACHBANK
    - OK

    B. Transferência enviada MACH
    - De:
      no-reply@mail.machbank.cl
    - Assunto:
      Realizaste una transferencia

    C. Transferência recebida MACH
    - De:
      noreply@somosmach.com
    - Assunto:
      Recibiste una transferencia

    D. Compra Tenpo
    - De:
      no-reply@tenpo.cl
    - Assunto:
      Compra

    E. Comprovante de transferência Tenpo
    - De:
      no-reply@tenpo.cl
    - Assunto:
      Comprobante de transferencia

    F. Global66
    Versão mais simples e segura:
    - De:
      no-reply@sender.global66.com

    Se quiser deixar mais restrito, crie filtros separados com:

    1)
    - De:
      no-reply@sender.global66.com
    - Assunto:
      Transacción

    2)
    - De:
      no-reply@sender.global66.com
    - Assunto:
      transferencia

    3)
    - De:
      no-reply@sender.global66.com
    - Assunto:
      envío

    4)
    - De:
      no-reply@sender.global66.com
    - Assunto:
      ha sido exitosa

    5)
    - De:
      no-reply@sender.global66.com
    - Assunto:
      te ha enviado dinero

    4. Observação sobre os e-mails promocionais da Tenpo
    Você comentou sobre excluir:
    - paratodos@tenpo.cl

    Na prática, isso provavelmente não é necessário, porque seus filtros da Tenpo já usam:
    - De: no-reply@tenpo.cl

    Então os e-mails promocionais de paratodos@tenpo.cl não devem entrar nesses filtros.

    5. Como conferir se deu certo
    - Vá em Configurações → Filtros e endereços bloqueados
    - Confira se todos os filtros aparecem na lista
    - Se quiser testar, abra um e-mail antigo que combine com uma dessas regras e veja se o marcador transactions foi aplicado
    - Se ao criar o filtro aparecer a opção Também aplicar o filtro às conversas correspondentes, marque para já etiquetar e-mails antigos também

    6. Configuração recomendada para cada filtro
    Eu recomendo marcar:
    - Aplicar o marcador: transactions
    - Também aplicar o filtro às conversas correspondentes
