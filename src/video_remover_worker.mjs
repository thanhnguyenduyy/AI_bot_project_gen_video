import path from 'node:path';
import { access, mkdir, rename, rm, writeFile } from 'node:fs/promises';
import { createInterface } from 'node:readline';
import { pathToFileURL } from 'node:url';

const DEFAULT_GWR_DIR = 'D:\\gemini-watermark-remover-main';
const DEFAULT_DENOISE_BACKEND = 'allenk-fdncnn-browser-spike';
const DEFAULT_TIMEOUT_MS = 6 * 60 * 1000;

function parseArgs(argv) {
    let gwrDir = DEFAULT_GWR_DIR;
    for (let i = 0; i < argv.length; i += 1) {
        if (argv[i] === '--gwr-dir' && argv[i + 1]) {
            gwrDir = argv[i + 1];
            i += 1;
        }
    }
    return { gwrDir: path.resolve(gwrDir) };
}

function emitJson(payload) {
    process.stdout.write(`${JSON.stringify(payload)}\n`);
}

async function importFromGwr(gwrDir, relativePath) {
    const targetPath = path.join(gwrDir, relativePath);
    await access(targetPath);
    return import(pathToFileURL(targetPath).href);
}

async function setControlValue(page, selector, value) {
    await page.evaluate(({ targetSelector, targetValue }) => {
        const control = document.querySelector(targetSelector);
        if (!control) throw new Error(`Cannot find control: ${targetSelector}`);
        control.value = String(targetValue);
        control.dispatchEvent(new Event('input', { bubbles: true }));
        control.dispatchEvent(new Event('change', { bubbles: true }));
    }, { targetSelector: selector, targetValue: value });
}

async function setCheckboxValue(page, selector, checked) {
    await page.evaluate(({ targetSelector, targetChecked }) => {
        const checkbox = document.querySelector(targetSelector);
        if (!checkbox) throw new Error(`Cannot find control: ${targetSelector}`);
        checkbox.checked = Boolean(targetChecked);
        checkbox.dispatchEvent(new Event('input', { bubbles: true }));
        checkbox.dispatchEvent(new Event('change', { bubbles: true }));
    }, { targetSelector: selector, targetChecked: checked });
}

async function setNumericInputValue(page, selector, value) {
    await page.evaluate(({ targetSelector, targetValue }) => {
        const input = document.querySelector(targetSelector);
        if (!input) throw new Error(`Cannot find control: ${targetSelector}`);
        if (input.hasAttribute('max') && Number(targetValue) > Number(input.getAttribute('max'))) {
            input.setAttribute('max', String(targetValue));
        }
        input.value = String(targetValue);
        input.dispatchEvent(new Event('input', { bubbles: true }));
        input.dispatchEvent(new Event('change', { bubbles: true }));
    }, { targetSelector: selector, targetValue: value });
}

async function readDownloadBuffer(page) {
    const base64 = await page.evaluate(async () => {
        const link = document.getElementById('downloadBtn');
        if (!link?.href || link.getAttribute('aria-disabled') === 'true') {
            throw new Error('Video export has no downloadable result');
        }
        const blob = await fetch(link.href).then((response) => response.blob());
        const reader = new FileReader();
        return await new Promise((resolve, reject) => {
            reader.onerror = () => reject(reader.error);
            reader.onload = () => {
                const result = String(reader.result || '');
                resolve(result.includes(',') ? result.split(',')[1] : result);
            };
            reader.readAsDataURL(blob);
        });
    });
    return Buffer.from(base64, 'base64');
}

async function processSingleVideo(context, pageUrl, job, sdk) {
    const { configureVideoPageTimeouts, waitForVideoProcessing } = sdk;
    const inputPath = path.resolve(job.input);
    const outputPath = path.resolve(job.output);
    const denoiseBackend = job.denoiseBackend || DEFAULT_DENOISE_BACKEND;
    const allowLowConfidence = job.allowLowConfidence !== false;
    const timeoutMs = Number.isFinite(job.timeoutMs) && job.timeoutMs > 0 ? job.timeoutMs : DEFAULT_TIMEOUT_MS;
    const bitrateMbps = Number.isFinite(job.bitrateMbps) && job.bitrateMbps > 0 ? job.bitrateMbps : null;

    await access(inputPath);
    await mkdir(path.dirname(outputPath), { recursive: true });

    const page = await context.newPage();
    configureVideoPageTimeouts(page);

    try {
        await page.goto(pageUrl, { waitUntil: 'domcontentloaded' });
        await page.locator('#fileInput').setInputFiles(inputPath);

        // Chờ UI đọc metadata video xong và mở khóa nút Xử lý
        await page.waitForFunction(() => {
            const btn = document.getElementById('processBtn');
            return Boolean(btn && !btn.disabled);
        }, { timeout: 30_000 });

        await page.evaluate((value) => {
            window.__gwrVideoOverrideDenoiseBackend = value;
        }, denoiseBackend);
        await setControlValue(page, '#denoiseBackend', denoiseBackend);

        if (allowLowConfidence) {
            await page.evaluate(() => {
                window.__gwrVideoOverrideAllowLowConfidence = true;
            });
            await setCheckboxValue(page, '#allowLowConfidence', true);
        }

        if (bitrateMbps) {
            const bitrateBps = bitrateMbps * 1_000_000;
            await page.evaluate((value) => {
                window.__gwrVideoOverrideBitrate = value;
            }, bitrateBps);
            await setNumericInputValue(page, '#videoBitrateMbps', bitrateMbps);
        }

        let lastPercent = -1;
        await page.locator('#processBtn').click();

        const { status, tone } = await waitForVideoProcessing(page, {
            timeoutMs,
            onProgress: (progress) => {
                const percent = Number.isFinite(progress?.progress)
                    ? Math.max(0, Math.min(100, Math.round(progress.progress * 100)))
                    : null;
                if (percent !== null && (percent === 100 || percent >= lastPercent + 10)) {
                    lastPercent = percent;
                    emitJson({
                        event: 'progress',
                        id: job.id,
                        percent,
                        phase: progress?.phase || 'export'
                    });
                }
            }
        });

        if (tone !== 'success') {
            throw new Error(status || 'Video watermark removal failed');
        }

        const buffer = await readDownloadBuffer(page);
        if (!buffer || buffer.length < 10_000) {
            throw new Error(`Exported video buffer too small (${buffer?.length || 0} bytes)`);
        }

        const tempOutput = `${outputPath}.tmp`;
        await writeFile(tempOutput, buffer);
        await rm(outputPath, { force: true });
        await rename(tempOutput, outputPath);

        return {
            output: outputPath,
            status,
            bytes: buffer.length
        };
    } finally {
        await page.close().catch(() => {});
    }
}

async function launchWorkerBrowser(chromium) {
    const attempts = [
        { label: 'chrome', options: { headless: true, channel: 'chrome' } },
        { label: 'msedge', options: { headless: true, channel: 'msedge' } },
        { label: 'bundled-chromium', options: { headless: true } }
    ];
    let lastError = null;
    for (const attempt of attempts) {
        try {
            return await chromium.launch(attempt.options);
        } catch (err) {
            lastError = err;
        }
    }
    throw lastError || new Error('Failed to launch any headless Chromium/Chrome browser');
}

async function main() {
    const { gwrDir } = parseArgs(process.argv.slice(2));
    const playwrightMod = await importFromGwr(gwrDir, 'node_modules/playwright/index.mjs');
    const videoSdkMod = await importFromGwr(gwrDir, 'src/sdk/video.js');
    const progressSdkMod = await importFromGwr(gwrDir, 'src/sdk/videoProgress.js');

    const chromium = playwrightMod.chromium || playwrightMod.default?.chromium;
    if (!chromium) {
        throw new Error(`Cannot resolve Playwright chromium from ${gwrDir}`);
    }

    const previewPagePath = path.join(gwrDir, 'dist', 'video-preview.html');
    await access(previewPagePath);

    const browser = await launchWorkerBrowser(chromium);
    const context = await browser.newContext();

    try {
        await videoSdkMod.withLocalVideoPreviewPage(previewPagePath, async (pageUrl) => {
            emitJson({ event: 'ready', gwrDir, pageUrl });

            const rl = createInterface({
                input: process.stdin,
                crlfDelay: Infinity
            });

            for await (const line of rl) {
                const trimmed = line.trim();
                if (!trimmed) continue;

                let msg;
                try {
                    msg = JSON.parse(trimmed);
                } catch (err) {
                    emitJson({ event: 'error', error: `Invalid JSON command: ${err.message}` });
                    continue;
                }

                if (msg.cmd === 'shutdown') {
                    break;
                }

                const jobId = msg.id ?? null;
                try {
                    const res = await processSingleVideo(context, pageUrl, msg, progressSdkMod);
                    emitJson({ event: 'result', id: jobId, ok: true, ...res });
                } catch (err) {
                    emitJson({
                        event: 'result',
                        id: jobId,
                        ok: false,
                        error: err?.message || String(err)
                    });
                }
            }
        });
    } finally {
        await context.close().catch(() => {});
        await browser.close().catch(() => {});
        emitJson({ event: 'closed' });
    }
}

main().catch((err) => {
    emitJson({ event: 'fatal', error: err?.message || String(err) });
    process.exitCode = 1;
});
