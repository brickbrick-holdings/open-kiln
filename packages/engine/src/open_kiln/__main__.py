"""One entry point for source installs and the frozen desktop sidecar."""
import argparse
import ipaddress
import os
import uvicorn


def main():
    parser = argparse.ArgumentParser(description='Open Kiln local engine')
    parser.add_argument('--host', default='127.0.0.1')
    parser.add_argument('--port', type=int, default=8000)
    parser.add_argument('--data-dir')
    parser.add_argument('--web-dir')
    args = parser.parse_args()
    local = args.host == 'localhost'
    try:
        local = local or ipaddress.ip_address(args.host).is_loopback
    except ValueError:
        pass
    if not local and not os.getenv('OPEN_KILN_TOKEN'):
        parser.error('Remote network bindings require OPEN_KILN_TOKEN')
    if args.data_dir:
        os.environ['OPEN_KILN_DATA_DIR'] = args.data_dir
    if args.web_dir:
        os.environ['OPEN_KILN_WEB_DIR'] = args.web_dir
    from open_kiln.app import create_app
    uvicorn.run(create_app(args.data_dir, args.web_dir), host=args.host, port=args.port, access_log=False)


if __name__ == '__main__':
    main()
