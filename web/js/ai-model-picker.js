export const modelPickerFields = `<div class="actions">
  <button type="button" id="discover-ai-models">获取模型</button>
  <span id="ai-model-status" role="status"></span>
</div><datalist id="ai-model-options"></datalist>`;

export function bindModelPicker(api, endpoint) {
  const dialog = document.querySelector("#editor");
  const form = document.querySelector("#editor-form");
  const fields = form.elements;
  const button = form.querySelector("#discover-ai-models");
  const status = form.querySelector("#ai-model-status");
  const options = form.querySelector("#ai-model-options");
  let request = 0;

  async function load() {
    const ticket = ++request;
    const data = Object.fromEntries(new FormData(form));
    options.replaceChildren();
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
      for (const model of models) {
        const option = document.createElement("option");
        option.value = model;
        options.append(option);
      }
      status.textContent = models.length ? `已获取 ${models.length} 个模型，可在模型名称中选择` : "接口未列出模型，可手动填写";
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
