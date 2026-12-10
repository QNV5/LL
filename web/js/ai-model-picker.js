export const modelPickerFields = `<div class="actions">
  <button type="button" id="discover-ai-models">获取模型</button>
  <span id="ai-model-status" role="status"></span>
</div>
<div id="ai-model-picker" hidden>
  <label class="field" for="ai-model-options">已获取的模型
    <select id="ai-model-options"></select>
  </label>
</div>`;

export function bindModelPicker(api, endpoint) {
  const dialog = document.querySelector("#editor");
  const form = document.querySelector("#editor-form");
  const fields = form.elements;
  const button = form.querySelector("#discover-ai-models");
  const status = form.querySelector("#ai-model-status");
  const picker = form.querySelector("#ai-model-picker");
  const options = form.querySelector("#ai-model-options");
  let request = 0;

  const syncSelection = () => {
    options.value = fields.model.value;
    if (options.selectedIndex < 0) options.selectedIndex = 0;
  };
  fields.model.addEventListener("input", syncSelection);
  options.onchange = () => {
    if (options.value) fields.model.value = options.value;
  };

  async function load() {
    const ticket = ++request;
    const data = Object.fromEntries(new FormData(form));
    picker.hidden = true;
    options.replaceChildren(new Option("请选择模型", ""));
    if (!fields.base_url.validity.valid) {
      button.disabled = false;
      status.textContent = "";
      return;
    }
    button.disabled = true;
    status.textContent = "正在获取模型…";
    try {
      const models = await api(endpoint + "/models", "POST", {
        format: data.format, base_url: data.base_url, api_key: data.api_key,
        model: data.model, clear_key: fields.clear_key?.checked ?? false,
      });
      if (ticket !== request || !dialog.open || !button.isConnected) return;
      for (const model of models) options.add(new Option(model, model));
      syncSelection();
      picker.hidden = !models.length;
      status.textContent = models.length ? `已获取 ${models.length} 个模型` : "接口未列出模型，可手动填写";
    } catch (error) {
      if (ticket === request && dialog.open && button.isConnected) status.textContent = error.message;
    } finally {
      if (ticket === request) button.disabled = false;
    }
  }

  button.onclick = load;
  for (const field of [fields.base_url, fields.format, fields.api_key, fields.clear_key]) {
    field?.addEventListener("change", load);
  }
  void load();
}
