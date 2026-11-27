# Perfis, privacidade, retenção e backup (proposta)

Proposta da equipe, **a validar com o SINDESEI-DF**. Não é parecer jurídico.

## Perfis e permissões

| Permissão | Administrador | Editor | Usuário comum |
|---|:-:|:-:|:-:|
| `documentos:visualizar` | sim | sim | sim |
| `documentos:cadastrar` | sim | sim | não |
| `documentos:editar` | sim | sim | não |
| `documentos:excluir` | sim | não | não |
| `documentos:permissoes` | sim | não | não |
| `usuarios:gerenciar` | sim | não | não |
| `auditoria:consultar` | sim | não | não |
| `configuracoes:administrar` | sim | não | não |

É a matriz do `seed.sql`. A exclusão fica só com o administrador porque é definitiva.

## Documentos confidenciais

- Quem criou sempre vê.
- Os demais só com autorização vigente, direta ou por grupo ativo.
- O administrador classifica e concede acesso, mas não abre sem autorização.
- **Limite dessa regra:** o administrador pode se autorizar, entrar em um grupo ou alterar o e-mail de um usuário e redefinir a senha dele. Isso fica na auditoria, mas não é impedido. Recomenda-se ter poucos administradores e revisar a auditoria.
- Quando o criador deixa a organização, o usuário deve ser **bloqueado**, não apagado.

## Grupos

- Criados e mantidos por quem tem `usuarios:gerenciar`.
- Grupos por função (ex.: Diretoria, Jurídico, Financeiro).
- Não são apagados: são desativados, o que suspende o acesso e preserva o histórico.
- Revisar os membros a cada 6 meses e a cada troca de diretoria.

## LGPD

- **Dados guardados:** nome, e-mail, CPF (opcional), telefone, cargo, departamento, registros de acesso (IP e navegador) e o que houver dentro dos documentos.
- **Minimização:** preencher CPF e telefone só se houver uso definido. A API devolve o CPF mascarado.
- **Atenção:** filiação a sindicato é dado pessoal sensível (art. 5º, II). Atas e listas podem conter esse e outros dados sensíveis; classificar como confidencial.
- **Definir com o SINDESEI:** finalidade e base legal, encarregado ou canal de contato, aviso de privacidade e como atender pedidos dos titulares.
- **Incidentes:** quando houver risco ou dano relevante, a Resolução CD/ANPD nº 15/2024 prevê comunicação à ANPD e aos titulares em 3 dias úteis (em dobro para agentes de pequeno porte) e registro dos incidentes por pelo menos 5 anos.
- **IA externa:** não enviar documentos a serviços de IA sem aprovação expressa.

## Retenção

| Item | Prazo proposto |
|---|---|
| Documentos institucionais | enquanto vigentes; descarte só por decisão registrada (CCTs e atas: guarda permanente) |
| Auditoria | 2 anos (nunca menos de 6 meses) |
| Contas de quem saiu | bloquear na hora; revisar a anonimização após 5 anos |
| Tokens de senha usados ou vencidos | 30 dias |
| Conversas do assistente (se existir) | 1 ano |

**O sistema ainda não aplica esses prazos automaticamente.**

## Backup

- Diário do banco (`pg_dump -Fc`) **e** da pasta de arquivos (`STORAGE_DIR`), no mesmo horário.
- Manter 7 cópias diárias, 4 semanais e 6 mensais.
- Ao menos uma cópia criptografada fora do servidor, com acesso restrito.
- Testar a restauração antes de entrar em uso e depois a cada 3 meses.
- Um documento excluído continua nos backups até eles expirarem; informar isso no aviso de privacidade.
