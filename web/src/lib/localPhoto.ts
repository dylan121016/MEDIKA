import { useEffect, useState } from "react";

/** A preview is owned only by the image currently on screen. */
export function useLocalPhoto(file?: File | null) {
  const [preview, setPreview] = useState<{ file: File; url: string } | null>(null);
  useEffect(() => {
    if (!file) {
      setPreview(null);
      return;
    }
    const url = URL.createObjectURL(file);
    setPreview({ file, url });
    return () => URL.revokeObjectURL(url);
  }, [file]);
  return preview?.file === file ? preview?.url : undefined;
}

/** Keep a small square crop of profile pictures. The camera file, name,
 * other people at the edges and EXIF location never go into the vault. */
export async function avatarFile(source: File) {
  const url = URL.createObjectURL(source);
  try {
    const image = new Image();
    image.src = url;
    await image.decode();
    const { naturalWidth: w, naturalHeight: h } = image;
    const size = Math.min(w, h);
    const canvas = document.createElement("canvas");
    canvas.width = canvas.height = Math.min(384, size);
    const ctx = canvas.getContext("2d");
    if (!ctx || size <= 0) throw new Error("Photo unavailable");
    ctx.drawImage(image, (w - size) / 2, (h - size) / 2, size, size, 0, 0, canvas.width, canvas.height);
    const blob = await new Promise<Blob | null>((done) => canvas.toBlob(done, "image/png"));
    if (!blob) throw new Error("Photo unavailable");
    return new File([blob], "Profile.png", { type: blob.type });
  } finally {
    URL.revokeObjectURL(url);
  }
}
