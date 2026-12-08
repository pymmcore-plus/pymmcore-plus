# Environment Variables

The following environment variables may be used to configure pymmcore-plus globally.

<small>*Boolean variables can be set to `1`, `0`, `True`, or `False` (case insensitive).*</small>

| <div style="width:140px">Variable</div>    | Description     | Default |
|--------------------------------------------|-----------------| ------- |
| **`PYMM_DEBUG_LOG`**  | Call `enableDebugLog(True)` when initializing a `CMMCore`.  |      |
| **`PYMM_STDERR_LOG`**  | Call `enableStderrLog(True)` when initializing a `CMMCore`.  |      |
| **`PYMM_BUFFER_SIZE_MB`**  | Circular buffer memory footprint in MB.  |  250 MB    |
| **`PYMM_STRICT_INIT_CHECKS`**  | Enable/disable strict initialization checks  |  Enabled    |
| **`PYMM_PARALLEL_INIT`**  | Enable/disable parallel device initialization  |  Enabled    |
| **`PYMM_LOG_LEVEL`**                       | pymmcore-plus [logging](./guides/logging.md) level.  | `'INFO'`    |
| **`PYMM_LOG_FILE`**   | Logfile location. | `pymmcore_plus.log` in the pymmcore-plus [log directory](./guides/logging.md#customizing-logging) |
| **`PYMM_LOG_RICH`**   | Use [rich](https://rich.readthedocs.io/) for stderr logging (requires `rich` to be installed). Adds some formatting overhead ([#449](https://github.com/pymmcore-plus/pymmcore-plus/issues/449)). | `"0"` (disabled) |
| **`MICROMANAGER_PATH`**   | Override location of Micro-Manager directory (with device adapters) | User-directory, described [here](./install.md#set-the-active-micro-manager-installation)   |
| **`PYMM_DOWNLOAD_BASE_URL`**   | Base URL (scheme and host) of the Micro-Manager download server used by `mmcore install`; for testing. | `https://download.micro-manager.org` |
| **`PYMM_SIGNALS_BACKEND`** | The event backend to use. Must be one of `'qt'`, `'psygnal'`, or `'auto'`  | `auto` (Qt if `QApplication` exists, otherwise psygnal) |
| **`PYMM_DISABLE_IPYTHON_COMPLETIONS`**  | Disable [Tab autocompletion for IPython](./guides/ipython_completion.md)  | `"0"`  (enabled) |
