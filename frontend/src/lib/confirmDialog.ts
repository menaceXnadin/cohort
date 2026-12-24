export interface ConfirmOptions {
  title: string;
  description?: string;
  /** The button that goes ahead, e.g. "Delete". */
  action: string;
  destructive?: boolean;
}

export interface ConfirmRequest extends ConfirmOptions {
  resolve: (ok: boolean) => void;
}

let show: ((request: ConfirmRequest) => void) | null = null;

/** Connected once by `<ConfirmDialogHost />` in `FluentRoot`. */
export const connectConfirmDialog = (handler: typeof show) => {
  show = handler;
};

/** Ask before going ahead (use instead of `window.confirm`): `if (!(await confirmDialog({…}))) return;` */
export const confirmDialog = (options: ConfirmOptions): Promise<boolean> =>
  new Promise((resolve) => (show ? show({ ...options, resolve }) : resolve(false)));
