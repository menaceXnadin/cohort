const MAX_SIDE = 1000;
const MAX_BYTES = 25_000_000;

export const asDataUrl = (blob: Blob) =>
  new Promise<string>((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve(String(reader.result));
    reader.onerror = () => reject(reader.error);
    reader.readAsDataURL(blob);
  });

/** Reads a picture file as a small upright JPEG (data URL), so that camera photos of many MB upload quickly. */
export const readPhoto = async (file: File): Promise<string> => {
  if (file.size > MAX_BYTES) throw new Error('This picture is larger than 25 MB. Choose a smaller one.');
  let picture: ImageBitmap;
  try {
    picture = await createImageBitmap(file);
  } catch {
    throw new Error("This picture can't be read. Use a JPG or PNG photo.");
  }
  const scale = Math.min(1, MAX_SIDE / Math.max(picture.width, picture.height));
  const canvas = document.createElement('canvas');
  canvas.width = Math.round(picture.width * scale);
  canvas.height = Math.round(picture.height * scale);
  const context = canvas.getContext('2d');
  if (!context) throw new Error("This browser can't read pictures.");
  context.fillStyle = 'white'; // behind transparent pictures
  context.fillRect(0, 0, canvas.width, canvas.height);
  context.drawImage(picture, 0, 0, canvas.width, canvas.height);
  picture.close();
  return canvas.toDataURL('image/jpeg', 0.9);
};
