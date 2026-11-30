"""Start the local server with a GPM key read exclusively from a hidden prompt."""
import getpass
import os
import sys
import warnings

import uvicorn

from app import gpm_routes
from app.gpm import GPMError


def main() -> int:
    try:
        with warnings.catch_warnings():
            warnings.simplefilter('error', getpass.GetPassWarning)
            api_key = getpass.getpass(
                'Pega tu API Key de GPM Portal y pulsa Enter (entrada oculta): ')
    except (getpass.GetPassWarning, OSError):
        print('No se puede garantizar una entrada oculta. Ejecuta el lanzador '
              'en una terminal interactiva de PowerShell, no en un panel de salida '
              'ni con entrada redirigida.', file=sys.stderr)
        return 1
    except EOFError:
        print('\nNo hay entrada disponible. Ejecuta el lanzador en una terminal '
              'interactiva de PowerShell.', file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print('\nArranque cancelado.', file=sys.stderr)
        return 130
    if not api_key.strip():
        print('La API Key no puede estar vacia. Ejecuta de nuevo el lanzador.', file=sys.stderr)
        return 1
    os.environ['GPM_PORTAL_API_KEY'] = api_key
    os.environ.setdefault('GPM_PORTAL_URL', 'https://gpmportal.greenpowermonitor.com')
    try:
        gpm_routes.get_portal()
        uvicorn.run('app.main:app', host='127.0.0.1', port=8765, reload=False, workers=1)
    except GPMError as error:
        print('No se pudo iniciar ATLWeb: ' + str(error), file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print('\nATLWeb detenido.', file=sys.stderr)
        return 130
    finally:
        gpm_routes.shutdown()
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
