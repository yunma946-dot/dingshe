(() => {
  const dialog = document.getElementById('contact-wechat-dialog');
  const openButton = document.getElementById('contact-wechat-open');
  const closeButton = document.getElementById('contact-wechat-close');
  const copyButton = document.getElementById('contact-wechat-copy');
  const field = document.getElementById('contact-wechat-id');
  const status = document.getElementById('contact-wechat-status');

  openButton.addEventListener('click', () => {
    status.textContent = '';
    dialog.showModal();
  });
  closeButton.addEventListener('click', () => dialog.close());
  dialog.addEventListener('click', event => {
    if (event.target === dialog) dialog.close();
  });
  copyButton.addEventListener('click', async () => {
    let copied = false;
    try {
      await navigator.clipboard.writeText(field.value);
      copied = true;
    } catch {
      field.focus({preventScroll: true});
      field.select();
      field.setSelectionRange(0, field.value.length);
      try {
        copied = document.execCommand('copy');
      } catch {
        copied = false;
      }
    }
    if (copied) copyButton.focus({preventScroll: true});
    status.textContent = copied ? '微信号已复制' : '已选中微信号，请手动复制';
  });
})();
