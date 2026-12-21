import argparse
import os
from tempfile import TemporaryDirectory

import crossplane
import unicodecsv as csv
from dotenv import load_dotenv

from utils import clone_repo, configure_logging, upload_log

# Load environment variables.
load_dotenv()
# Assumes an Azure storage connection string is defined as an environment variable.
CONN_STR = os.getenv("AZURE_STORAGE_CONNECTION_STRING")
# Assumes a GitHub access token secret is present as an environment variable.
GITHUB_ACCESS_TOKEN = os.getenv("GITHUB_ACCESS_TOKEN")
GITHUB_REPO = os.getenv("GITHUB_REPO")

# Configure logging.
LOGGER = configure_logging()


def parse_nginx_config(dest_path, output_path="dbca_subdomains_auth.csv"):
    """Parse the Nginx configuration at `dest_path` and export a summary CSV to `output_path`."""
    nginx_conf = crossplane.parse(dest_path)
    config_list = nginx_conf["config"]
    sites_enabled_configs = [c for c in config_list if "nginx/sites-enabled" in c["file"]]
    parsed = []
    for config in sites_enabled_configs:
        parsed += config["parsed"]

    LOGGER.info(f"Exporting to {output_path}")
    with open(output_path, "wb") as out_csv:
        writer = csv.writer(out_csv)

        for p in parsed:
            block = p["block"]
            server_name = None
            server_name_includes = []
            locations = []
            for part in block:
                if part["directive"] == "server_name":
                    server_name = part["args"][0]
                if part["directive"] == "include":
                    server_name_includes.append(" ".join(part["args"]))
                if part["directive"] == "location":
                    # Skip redirects
                    if part["block"][0]["directive"] == "return":
                        continue
                    path = " ".join(part["args"])
                    includes = []
                    for subpart in part["block"]:
                        if subpart["directive"] == "proxy_pass":
                            args = "".join(subpart["args"])
                        if subpart["directive"] == "include":
                            args = " ".join(subpart["args"])
                            if "auth2" in args:
                                includes.append(args)
                    locations.append((path, includes))

            for loc in locations:
                writer.writerow([server_name, ", ".join(server_name_includes), loc[0], ", ".join(loc[1])])

    return output_path


def parse_nginx(output_path="dbca_subdomains_auth.csv", container_dest=None):
    """Clone the Nginx config, parse it, export a local CSV, and optionally upload it to a container."""
    if container_dest and not CONN_STR:
        raise ValueError("AZURE_STORAGE_CONNECTION_STRING must be set when a destination container is specified.")

    repo_dest = TemporaryDirectory()
    cloned_repo = clone_repo(repo_dest.name, GITHUB_ACCESS_TOKEN, GITHUB_REPO)

    if cloned_repo:
        # Parse the Nginx conf to a local CSV file.
        exported_csv = parse_nginx_config(os.path.join(repo_dest.name, "nginx", "nginx.conf"), output_path)
        # Optionally upload the exported CSV to blob storage.
        if container_dest:
            upload_log(exported_csv, container_dest, CONN_STR, blob_name="dbca_subdomains_auth.csv")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="A script to parse and summarise DBCA Nginx configuration.")
    parser.add_argument(
        "-c",
        "--container",
        help="The destination container name for upload (optional; omit to only export the CSV locally)",
        default=None,
        action="store",
        required=False,
    )
    parser.add_argument(
        "-o",
        "--output",
        help="The local CSV output path (optional, default 'dbca_subdomains_auth.csv')",
        default="dbca_subdomains_auth.csv",
        action="store",
        required=False,
    )
    args = parser.parse_args()
    if args.container and not CONN_STR:
        parser.error("AZURE_STORAGE_CONNECTION_STRING must be set when --container is specified.")
    parse_nginx(
        output_path=args.output,
        container_dest=args.container,
    )
