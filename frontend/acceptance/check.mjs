import { readFile } from "node:fs/promises";
import assert from "node:assert/strict";
import { performance } from "node:perf_hooks";
import { chromium } from "playwright";

const [baseURL, stateFile] = process.argv.slice(2);
const state = JSON.parse(await readFile(stateFile, "utf8"));
const executablePath = process.env.ACCEPTANCE_CHROMIUM_EXECUTABLE;
const browser = await chromium.launch(executablePath ? { executablePath } : { channel: "chromium" });
const page = await browser.newPage({ baseURL });
const times = {};

async function measure(label, action) {
  const started = performance.now();
  await action();
  times[label] = (performance.now() - started) / 1000;
  assert(times[label] <= 3, `${label}: ${times[label]} s`);
}

try {
  await measure("login_page_seconds", async () => {
    await page.goto("/");
    await page.getByRole("heading", { name: "Вход в личный кабинет" }).waitFor();
  });
  await page.getByLabel("Логин", { exact: true }).fill(state.engineer.username);
  await page.getByLabel("Пароль", { exact: true }).fill(state.engineer.password);
  await page.getByRole("button", { name: "Войти", exact: true }).click();
  await page.getByRole("heading", { name: "Производственные линии" }).waitFor();
  await measure("journal_open_seconds", async () => {
    await page.getByRole("link", { name: "Журнал", exact: true }).click();
    await page.getByRole("table", { name: "Журнал проверок" }).waitFor();
  });
  await page.getByRole("textbox", { name: "Партия", exact: true }).fill(state.batch);
  await page.getByRole("button", { name: "Показать" }).click();
  const shot = page.locator(`a[href="/frames/${state.frame_id}"]`);
  await shot.waitFor();
  await measure("card_from_journal_seconds", async () => {
    await shot.click();
    await page.getByRole("heading", { name: "Решение инженера" }).waitFor();
    await page.getByRole("group", { name: "Слои сегментации" }).waitFor();
    await page.waitForFunction(() => {
      const original = document.querySelector("img.original");
      return original?.complete && original.naturalWidth > 0;
    });
  });
  const firstLayer = page.getByRole("checkbox", { name: "Класс 1", exact: true });
  const secondLayer = page.getByRole("checkbox", { name: "Класс 2", exact: true });
  const positiveLayer = page.getByRole("checkbox", { name: `Класс ${state.positive_class}`, exact: true });
  const original = page.locator(".layered-image");
  const unchanged = await original.screenshot();
  const maskLoaded = page.waitForResponse((response) =>
    response.url().endsWith(`/masks/${state.positive_class}`) && response.ok());
  await positiveLayer.check();
  await maskLoaded;
  assert(!(await original.screenshot()).equals(unchanged), "The positive mask must change the rendered image");
  await positiveLayer.uncheck();
  await firstLayer.check();
  await secondLayer.check();
  assert.equal(await page.locator(".defect-layer").count(), 2);
  const alignment = await page.locator(".defect-layer").first().evaluate((element) => {
    const rect = element.getBoundingClientRect();
    const image = element.parentElement.querySelector("img").getBoundingClientRect();
    return {
      supported: CSS.supports("mask-mode", "luminance"),
      differences: ["x", "y", "width", "height"].map((key) => Math.abs(rect[key] - image[key])),
    };
  });
  assert(alignment.supported && alignment.differences.every((difference) => difference <= 0.5), JSON.stringify(alignment));
  await firstLayer.uncheck();
  assert.equal(await page.locator(".defect-layer").getAttribute("data-class"), "2");
  await page.getByRole("combobox", { name: "Решение", exact: true }).selectOption("needs_recheck");
  await page.getByRole("button", { name: "Сохранить решение" }).click();
  await page.getByText("Решение сохранено.", { exact: true }).waitFor();
  await page.getByText("Предыдущие решения", { exact: true }).waitFor();
  await page.getByRole("button", { name: "Выйти", exact: true }).click();
  await page.getByLabel("Логин", { exact: true }).fill(process.env.ADMIN_USERNAME);
  await page.getByLabel("Пароль", { exact: true }).fill(process.env.ADMIN_PASSWORD);
  await page.getByRole("button", { name: "Войти", exact: true }).click();
  await page.getByRole("link", { name: "Модели и аудит", exact: true }).click();
  const classifiers = page.getByRole("table", { name: "Классификатор", exact: true });
  const baseline = classifiers.locator("tr").filter({ has: page.locator(`code[title="${state.baseline_model.split(":").at(-1)}"]`) });
  const alternate = classifiers.locator("tr").filter({ has: page.getByRole("button", { name: "Активировать" }) });
  await alternate.getByRole("button", { name: "Активировать" }).click();
  await baseline.getByRole("button", { name: "Активировать" }).click();
  await baseline.getByText("Активна", { exact: true }).waitFor();
  await page.getByRole("table", { name: "События аудита", exact: true }).waitFor();
  console.log(JSON.stringify({ browser: times }));
} finally {
  await browser.close();
}
