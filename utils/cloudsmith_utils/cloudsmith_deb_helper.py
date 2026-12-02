#!/usr/bin/python3

# File name: cloudsmith_deb_helper.py
# Author: Nicu Siderias <nicu.siderias@analog.com>
# Description: Helper script for interacting with the Cloudsmith package repository API
#              for Debian (.deb) packages. Provides functions to upload, download,
#              delete, and promote deb packages across repository components.
#              Requires CLOUDSMITH_API_KEY environment variable.

import os
import sys
import tempfile
import argparse
import subprocess
from concurrent.futures import ThreadPoolExecutor, as_completed

import cloudsmith_helper as cs

import logging
logger = logging.getLogger(f"{cs.logger.name}.{__name__}")


########################### Define Arguments #############################
def _set_arguments():
    args_parser = argparse.ArgumentParser(
        prog="Cloudsmith Deb Helper Script",
        description="Helper script for Debian package operations on Cloudsmith. "
                    "Required environmental variables: CLOUDSMITH_API_KEY. Requires the python package: cloudsmith-cli",
        epilog="Common error codes: 400: Bad Request, 401: Unauthorized, 403: Forbidden, 404: Not Found, 422: Unprocessable Entity. "
               "https://docs.cloudsmith.com/api/error-handling")
    args_parser.add_argument('--method', help="Method to invoke from this script.")
    args_parser.add_argument('--package_version', help="The version of the package, it is the location where you expect to find the package in a folder structure.")
    args_parser.add_argument('--package_name', help="The name of the package.")
    args_parser.add_argument('--package_tags', help="List of tags for a package separated by a `,`.")
    args_parser.add_argument('--local_path', help="Local path of a package to be uploaded to Cloudsmith.")
    args_parser.add_argument('--repo', help="Name of the Cloudsmith repositories to perform the actions.")
    args_parser.add_argument('--debug', action='store_true', help="Enable debug logging.")
    args_parser.add_argument('--distro', help="Linux distribution for deb packages (e.g., ubuntu, debian).")
    args_parser.add_argument('--release', help="Distribution release codename for deb packages (e.g., jammy, bookworm).")
    args_parser.add_argument('--component', help="Repository component for deb packages (e.g., main, unstable).")
    args_parser.add_argument('--dsc_file', help="Path to the .dsc file for source package uploads.")
    args_parser.add_argument('--sources_file', help="Path to the .orig.tar.gz file.")
    args_parser.add_argument('--changes_file', help="Path to the .debian.tar.xz file.")
    args_parser.add_argument('--file_type', help="Filter downloads by type: 'binary' (.deb) or 'source' (.dsc + tarballs).")
    args_parser.add_argument('--source_component', help="Component to promote FROM.")
    args_parser.add_argument('--target_component', help="Component to promote TO.")
    args_parser.add_argument('--keep_source', action='store_true', help="Keep the package in the source component after promotion.")

    return args_parser.parse_args()


def _matches_file_type(filename, file_type):
    """
    Check if a filename matches the requested file type category.

    :param filename: `String` the actual filename (e.g., `fru-tools_1.0.5-1_armhf.deb`).
    :param file_type: `String` category to match: `"binary"`, `"source"`, or `None` for all.
    :return: `Bool` True if the filename matches the requested type.
    """
    if not file_type:
        return True

    if file_type == "binary" and filename.endswith(".deb"):
        return True

    if file_type == "source" and (filename.endswith(".dsc") or ".orig.tar." in filename or ".debian.tar." in filename):
        return True

    return False


@cs._log_on_exit
def deploy_deb(local_path=None, repo=None, distro=None, release=None, component=None, package_tags=None):
    """
    Upload a .deb package to Cloudsmith.

    :param local_path: `String` relative (or absolute) path to the `.deb` package to be uploaded to Cloudsmith.
    :param repo: `String` Cloudsmith repository name.
    :param distro: `String` Linux distribution for the `.deb` package (e.g., `ubuntu`, `debian`). Default debian.
    :param release: `String` distribution release codename (e.g., `jammy`, `bookworm`). Default trixie.
    :param component: `String` repository component (e.g., `main`, `unstable`). Optional.
    :param package_tags: `String` tags to be assigned to the package, separated by a `,`.
    """

    local_path = cs._resolve_param(local_path, 'local_path', context="to deploy a deb package.")
    repo = cs._resolve_param(repo, 'repo', context="to deploy a deb package.")
    distro = cs._resolve_param(distro, 'distro', default="debian")
    release = cs._resolve_param(release, 'release', default="trixie")
    component = cs._resolve_param(component, 'component')
    package_tags = cs._resolve_param(package_tags, 'package_tags')

    cloudsmith_repo = cs._format_repo(repo)
    cmd = ["cloudsmith", "push", "deb", "-SW", "--republish", f"{cloudsmith_repo}/{distro}/{release}", local_path]

    if package_tags:
        cmd.extend(["--tags", package_tags])
    if component:
        component = component.strip()
        cmd.extend(["--component", component])

    output = subprocess.run(cmd, capture_output=True)
    if output.returncode == 0:
        logger.info(f"Package successfully uploaded package:{local_path} to repo:{cloudsmith_repo} with distro:{distro} release:{release} component:{component} package_tags:{package_tags}")
    else:
        raise RuntimeError(f"cmd: {cmd} failed with exit code {output.returncode}! stderr: {output.stderr.decode('utf-8')} stdout: {output.stdout.decode('utf-8')}")


@cs._log_on_exit
def deploy_deb_source(dsc_file=None, repo=None, distro=None, release=None, component=None, package_tags=None, sources_file=None, changes_file=None):
    """
    Upload Debian sources to Cloudsmith.

    :param dsc_file: `String` path to the `.dsc` description file.
    :param repo: `String` Cloudsmith repository name.
    :param distro: `String` Linux distribution (e.g., `ubuntu`, `debian`). Default debian.
    :param release: `String` distribution release codename (e.g., `jammy`, `bookworm`). Default trixie.
    :param component: `String` repository component (e.g., `main`, `unstable`). Optional.
    :param package_tags: `String` tags to be assigned to the package, separated by a `,`.
    :param sources_file: `String` path to the source tarball.
    :param changes_file: `String` path to the .debian file.
    """

    dsc_file = cs._resolve_param(dsc_file, 'dsc_file', context="to deploy a source package.")
    repo = cs._resolve_param(repo, 'repo', context="to deploy a source package.")
    sources_file = cs._resolve_param(sources_file, 'sources_file', context="to deploy a source package.")
    changes_file = cs._resolve_param(changes_file, 'changes_file', context="to deploy a source package.")
    distro = cs._resolve_param(distro, 'distro', default="debian")
    release = cs._resolve_param(release, 'release', default="trixie")
    component = cs._resolve_param(component, 'component')
    package_tags = cs._resolve_param(package_tags, 'package_tags')

    cloudsmith_repo = cs._format_repo(repo)
    cmd = ["cloudsmith", "push", "deb", "-SW", "--republish", f"{cloudsmith_repo}/{distro}/{release}", dsc_file,
           f"--sources-file={sources_file}", f"--changes-file={changes_file}"]

    if package_tags:
        cmd.extend(["--tags", package_tags])
    if component:
        component = component.strip()
        cmd.extend(["--component", component])

    output = subprocess.run(cmd, capture_output=True)
    if output.returncode == 0:
        logger.info(f"Package successfully uploaded from .dsc file:{dsc_file} to repo:{cloudsmith_repo} with distro:{distro} release:{release} component:{component} package_tags:{package_tags}")
    else:
        raise RuntimeError(f"cmd: {cmd} failed with exit code {output.returncode}! stderr: {output.stderr.decode('utf-8')} stdout: {output.stdout.decode('utf-8')}")


@cs._log_on_exit
def remove_deb(package_version=None, package_name=None, component=None, repo=None):
    """
    Delete deb packages matching a version, name, and component.

    Filters by `deb_component:` so packages in one component can be deleted
    without affecting others. Defaults to component `main` if not specified.
    Use `"*"` for component to match all components.

    :param package_version: `String` version of the package. Use `"*"` to match all.
    :param package_name: `String` name of the package. Use `"*"` to match all.
    :param component: `String` deb component to filter by (e.g., `dev`, `main`). Defaults to `main`.
    :param repo: `String` Cloudsmith repository name.
    """
    repo = cs._resolve_param(repo, 'repo', context="to remove a deb package.")
    package_version = cs._resolve_param(package_version, 'package_version', context="to remove a deb package.")
    package_name = cs._resolve_param(package_name, 'package_name', context="to remove a deb package.")
    component = cs._resolve_param(component, 'component', default="main")

    if component == "*":
        return cs.remove_item_from_location(package_version, package_name, repo=repo)

    query_parts = []
    if package_version and package_version != "*":
        query_parts.append(f"version:{package_version}")
    if package_name and package_name != "*":
        query_parts.append(f"name:{package_name}")
    query_parts.append(f"deb_component:{component}")
    query = "+".join(query_parts)

    cloudsmith_repo = cs._format_repo(repo)
    logger.info(f"Deleting deb package(s) matching query '{query}' from repo {cloudsmith_repo}")
    packages = cs._get_all_packages(query, repo)
    if not packages:
        logger.info("No packages found to delete.")
        return

    def delete_package(package):
        logger.info(f"Deleting package {package['name']} with identifier {package['identifier_perm']}")
        url = f"{cs.API_URL}/packages/{cloudsmith_repo}/{package['identifier_perm']}"
        for attempt in range(3):
            r = cs._get_session().delete(url)
            if r.ok:
                break
            if attempt < 2:
                import time
                time.sleep(2)
                logger.warning(f"Attempt {attempt + 1} failed with status {r.status_code}, retrying...")
            else:
                raise RuntimeError(f"Request to the Cloudsmith API failed - DELETE {url} returned {r.status_code}")
        logger.info(f"Package {package['name']} with identifier {package['identifier_perm']} was deleted")

    with ThreadPoolExecutor(max_workers=10) as executor:
        futures = {executor.submit(delete_package, package): package for package in packages}
        for future in as_completed(futures):
            future.result()


@cs._log_on_exit
def get_deb(package_name=None, component=None, repo=None, package_version=None, file_type=None, dest_dir=None):
    """
    Download deb packages from Cloudsmith, filtered by component and file type.

    Queries by `name:` and `deb_component:` and saves files using their actual
    filename (e.g., `fru-tools_1.0.5-1_armhf.deb`) rather than just the package name.

    :param package_name: `String` name of the package to download.
    :param component: `String` deb component to filter by. Defaults to `main`.
    :param repo: `String` Cloudsmith repository name.
    :param package_version: `String` deb version to filter by (e.g., `1.0.5-1`). Optional.
    :param file_type: `String` filter by file category: `"binary"` (.deb), `"source"` (.dsc + tarballs), or `None` for all.
    :param dest_dir: `String` base directory to save files into. If `None`, uses component name as subdirectory.
    :return: `List` of downloaded packages (each a dict with `filename`, `component`, `package`).
    """
    repo = cs._resolve_param(repo, 'repo', context="to download a deb package.")
    package_name = cs._resolve_param(package_name, 'package_name', context="to download a deb package.")
    component = cs._resolve_param(component, 'component', default="main")
    package_version = cs._resolve_param(package_version, 'package_version')
    file_type = cs._resolve_param(file_type, 'file_type')

    query_parts = []
    if package_name and package_name != "*":
        query_parts.append(f"name:{package_name}")
    if component and component != "*":
        query_parts.append(f"deb_component:{component}")
    if package_version and package_version != "*":
        query_parts.append(f"version:{package_version}")
    query = "+".join(query_parts)

    cloudsmith_repo = cs._format_repo(repo)
    packages = cs._get_all_packages(query, cloudsmith_repo)
    if not packages:
        logger.info("No packages found matching the query.")
        return []

    downloaded = []
    for package in packages:
        pkg_component = package.get('identifiers', {}).get('deb_component', 'unknown')
        pkg_dest_dir = dest_dir if dest_dir else pkg_component
        os.makedirs(pkg_dest_dir, exist_ok=True)

        for file_entry in package.get('files', []):
            filename = file_entry['filename']
            if not _matches_file_type(filename, file_type):
                continue
            dest_path = os.path.join(pkg_dest_dir, filename)
            logger.info(f"Downloading {filename} to {dest_path}")
            response = cs._get_session().get(file_entry['cdn_url'])
            if response.status_code != 200:
                raise RuntimeError(f"Download failed for {filename}. Status code: {response.status_code}")
            with open(dest_path, "wb") as f:
                f.write(response.content)
            downloaded.append({'filename': filename, 'component': pkg_component, 'package': package['name']})

    logger.info(f"{len(downloaded)} file(s) downloaded")
    return downloaded


@cs._log_on_exit
def promote_deb(package_name=None, package_version=None, source_component=None, target_component=None, repo=None, keep_source=None):
    """
    Promote a deb package from one component to another.

    Downloads the package (binary and/or source) from `source_component`,
    re-uploads it to `target_component`, and optionally deletes it from
    `source_component`. Handles both `.deb` binaries and `.dsc` source
    packages together.

    :param package_name: `String` name of the package to promote.
    :param package_version: `String` deb version (e.g., `2.0.0-1`).
    :param source_component: `String` component to promote FROM.
    :param target_component: `String` component to promote TO.
    :param repo: `String` Cloudsmith repository name.
    :param keep_source: `Bool` if True, keep the package in the source component. Defaults to False.
    """
    repo = cs._resolve_param(repo, 'repo', context="to promote a deb package.")
    package_name = cs._resolve_param(package_name, 'package_name', context="to promote a deb package.")
    package_version = cs._resolve_param(package_version, 'package_version', context="to promote a deb package.")
    source_component = cs._resolve_param(source_component, 'source_component', context="to promote a deb package.")
    target_component = cs._resolve_param(target_component, 'target_component', context="to promote a deb package.")
    keep_source = cs._resolve_param(keep_source, 'keep_source', default=False)

    cloudsmith_repo = cs._format_repo(repo)
    query = f"name:{package_name}+version:{package_version}+deb_component:{source_component}"
    packages = cs._get_all_packages(query, cloudsmith_repo)
    if not packages:
        logger.info(f"No packages found for {package_name} {package_version} in component {source_component}.")
        return

    distro = packages[0]['distro']['slug']
    release = packages[0]['distro_version']['slug']
    logger.info(f"Promoting {package_name} {package_version} from {source_component} to {target_component} ({distro}/{release})")

    tmp_dir = tempfile.mkdtemp(prefix="promote_deb_")

    downloaded = get_deb(package_name=package_name, component=source_component,
                         repo=cloudsmith_repo, package_version=package_version, dest_dir=tmp_dir)
    if not downloaded:
        raise RuntimeError(f"Failed to download any files for {package_name} {package_version} from {source_component}")
    dsc_file = None
    sources_file = None
    changes_file = None
    for entry in downloaded:
        file_path = os.path.join(tmp_dir, entry['filename'])
        if entry['filename'].endswith('.deb'):
            deploy_deb(local_path=file_path, repo=cloudsmith_repo, distro=distro, release=release, component=target_component)
        elif entry['filename'].endswith('.dsc'):
            dsc_file = file_path
        elif '.orig.tar.' in entry['filename']:
            sources_file = file_path
        elif '.debian.tar.' in entry['filename']:
            changes_file = file_path
    if dsc_file:
        deploy_deb_source(dsc_file=dsc_file, repo=cloudsmith_repo, distro=distro, release=release,
                          component=target_component, sources_file=sources_file, changes_file=changes_file)

    if not keep_source:
        logger.info(f"Deleting {package_name} {package_version} from {source_component}")
        remove_deb(package_version=package_version, package_name=package_name, component=source_component, repo=cloudsmith_repo)

    logger.info(f"Promotion of {package_name} {package_version} from {source_component} to {target_component} complete")


########################### Main #########################################
if __name__ == "__main__":
    args = _set_arguments()

    if not args:
        raise RuntimeError("cloudsmith_deb_helper: Arguments failed to parse or are missing, try using `-h`")

    available_methods = cs._get_public_methods(sys.modules[__name__])

    if args.method is None:
        cs._configure_logger(True)
        logger.warning("Method argument is missing! Available methods:")
        for method in available_methods:
            first_line = (method.__doc__ or "").strip().split('\n')[0]
            params = ", ".join(cs.inspect.signature(method).parameters)
            header = f"{method.__name__}({params})"
            if len(header) > 60:
                logger.info(f"  {method.__name__:60s} {first_line}\n\t({params})")
            else:
                logger.info(f"  {header:60s} {first_line}")
    else:
        if not args.repo:
            raise RuntimeError("cloudsmith_deb_helper: --repo is required.")
        cs.args = args
        cs._configure_logger(True, args.debug)
        method_map = {m.__name__: m for m in available_methods}
        if args.method not in method_map:
            raise RuntimeError(f"cloudsmith_deb_helper: Method not found: {args.method}")
        logger.info(args.method)
        method_map[args.method]()
