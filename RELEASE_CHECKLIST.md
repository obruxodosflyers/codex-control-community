# Public beta release checklist

- [ ] Confirmar titular e copyright do projeto.
- [x] Verificar licença da fonte Inter e incluí-la no pacote.
- [ ] Executar secret scan e revisar o resultado manualmente.
- [ ] Confirmar que `dados`, bancos, logs, DPAPI e OAuth não estão no Git.
- [ ] Rodar testes em Windows 10 e Windows 11 limpos.
- [ ] Validar instalação, atualização, rollback e desinstalação.
- [ ] Gerar `SHA256SUMS.txt` para todos os artefatos.
- [ ] Configurar GitHub Security Advisories.
- [ ] Publicar como prerelease; não marcar como estável.
