import * as imgly from "@imgly/background-removal";

export async function removeBackground(imageBlob: Blob, onProgress: (progress: number) => void): Promise<Blob> {
    const img = await createImageBitmap(imageBlob);
    let width = img.width;
    let height = img.height;
    const maxDimension = 2048;

    if (width > maxDimension || height > maxDimension) {
        const ratio = Math.min(maxDimension / width, maxDimension / height);
        width = Math.round(width * ratio);
        height = Math.round(height * ratio);
    }

    const canvas = document.createElement("canvas");
    canvas.width = width;
    canvas.height = height;
    const ctx = canvas.getContext("2d");
    if (!ctx) throw new Error("Canvas context not found");
    ctx.drawImage(img, 0, 0, width, height);
    img.close();

    const downscaledBlob = await new Promise<Blob>((resolve) =>
        canvas.toBlob((blob) => resolve(blob!), "image/png")
    );

    const blob = await imgly.removeBackground(downscaledBlob, {
        model: "isnet_quint8",
        output: { format: "image/png" },
        progress: (key: string, current: number, total: number) => {
            onProgress(Math.round((current / total) * 100));
        }
    });

    return blob;
}
