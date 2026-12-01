// The question before quitting (ENGINE 11.1): closing the last window, or
// Quit, is held back while the engine asks about files that are not saved.
// It is apart from Electron so that it can be tested without a window.

export interface QuitHost {
  /** Call a method of the engine.  Rejects when the engine is gone. */
  call(method: string, ...params: unknown[]): Promise<unknown>;
  /** Bring forward the window where the engine shows its question. */
  show(): void;
  /** Quit, with nothing more asked. */
  quit(): void;
}

function within<T>(promise: Promise<T>, ms: number): Promise<T> {
  return new Promise<T>((resolve, reject) => {
    const timer = setTimeout(() => reject(new Error("the engine did not answer")), ms);
    promise.then(
      (value) => {
        clearTimeout(timer);
        resolve(value);
      },
      (error: unknown) => {
        clearTimeout(timer);
        reject(error instanceof Error ? error : new Error(String(error)));
      },
    );
  });
}

export class QuitGuard {
  /** Whether the question is being asked now. */
  asking = false;
  private readonly patience: number;

  /** PATIENCE is how many milliseconds the engine has to say what is unsaved. */
  constructor(patience = 2000) {
    this.patience = patience;
  }

  /**
   * Whether a request to close the last window, or to quit, is held back and
   * asked about.  It is not while the question is open: a second request
   * closes without an answer, so an engine that does not respond cannot keep
   * a window open.  The recovery journal still has the text.
   */
  holds(state: { quitting: boolean; restarting: boolean; attached: boolean }): boolean {
    return !this.asking && !state.quitting && !state.restarting && state.attached;
  }

  /**
   * Ask, and quit unless the user cancels.  With nothing unsaved the
   * application quits at once.  Otherwise the engine's `engine.exit` command
   * is run, which shows the question in the window.  The command stops the
   * engine if the answer is to quit, and returns if it is not.  Resolves
   * with whether the application stays open.
   */
  async ask(host: QuitHost): Promise<boolean> {
    this.asking = true;
    try {
      let unsaved: unknown;
      try {
        unsaved = await within(host.call("engine.unsaved"), this.patience);
      } catch {
        host.quit(); // an engine that cannot say is not waited for
        return false;
      }
      if (!Array.isArray(unsaved) || unsaved.length === 0) {
        host.quit();
        return false;
      }
      host.show();
      try {
        await host.call("engine.call", "engine.exit", []);
      } catch {
        host.quit(); // the engine stopped, or the question could not be asked
        return false;
      }
      return true;
    } finally {
      this.asking = false;
    }
  }
}
