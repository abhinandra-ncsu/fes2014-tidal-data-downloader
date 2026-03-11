"""
Download FES2014 data (elevation + currents) from AVISO FTP server.
Streams large files to disk first, then extracts. Handles FTP timeouts
by reconnecting between files.
"""

import ftplib
import os
import tarfile
import lzma
import posixpath
import shutil
from dotenv import load_dotenv

load_dotenv()

USERNAME = os.getenv("AVISO_USERNAME")
PASSWORD = os.getenv("AVISO_PASSWORD")
FTP_HOST = "ftp-access.aviso.altimetry.fr"
LOCAL_DIR = "./tide_models/fes2014"
TEMP_DIR = "./tide_models/_temp"
REMOTE_BASE = "auxiliary/tide_model"

# Files to download: (remote_path_components, is_tar)
FILES = [
    (["fes2014_elevations_and_load", "readme_fes2014_elevation_and_load_v1.2.txt"], False),
    (["fes2014_elevations_and_load", "fes2014b_elevations", "ocean_tide.tar.xz"], True),
    (["fes2014a_currents", "readme_fes2014_currents_v1.2.txt"], False),
    (["fes2014a_currents", "eastward_velocity.tar.xz"], True),
    (["fes2014a_currents", "northward_velocity.tar.xz"], True),
]


def connect_ftp():
    """Create a fresh FTP connection."""
    print(f"Connecting to {FTP_HOST}...")
    ftp = ftplib.FTP(FTP_HOST, timeout=600)
    ftp.login(USERNAME, PASSWORD)
    print(f"Logged in as {USERNAME}")
    return ftp


def download_to_disk(ftp, remote_components, local_path, max_retries=3):
    """Stream FTP file directly to disk with progress and retry on connection reset."""
    remote_file = posixpath.join(REMOTE_BASE, *remote_components)

    # Get file size (some FTP servers don't support SIZE — need binary mode)
    size = None
    try:
        ftp.voidcmd("TYPE I")  # switch to binary mode for SIZE
        size = ftp.size(remote_file)
        size_mb = size / (1024 * 1024) if size else 0
        print(f"  Remote file size: {size_mb:.1f} MB")
    except Exception:
        size_mb = 0
        print("  Remote file size: unknown")

    os.makedirs(os.path.dirname(local_path), exist_ok=True)

    # Check if already downloaded
    if os.path.exists(local_path) and size and os.path.getsize(local_path) == size:
        print(f"  Already downloaded: {local_path}")
        return ftp

    for attempt in range(1, max_retries + 1):
        try:
            bytes_downloaded = [0]
            with open(local_path, "wb") as f_out:
                def callback(data):
                    f_out.write(data)
                    bytes_downloaded[0] += len(data)
                    mb = bytes_downloaded[0] / (1024 * 1024)
                    if size_mb > 0:
                        pct = (mb / size_mb) * 100
                        print(f"\r  Progress: {mb:.1f} / {size_mb:.1f} MB ({pct:.0f}%)", end="", flush=True)
                    else:
                        print(f"\r  Downloaded: {mb:.1f} MB", end="", flush=True)

                ftp.retrbinary(f"RETR {remote_file}", callback, blocksize=65536)

            print()  # newline
            return ftp

        except (ftplib.error_temp, ConnectionResetError, TimeoutError, OSError) as e:
            print(f"\n  Connection error on attempt {attempt}/{max_retries}: {e}")
            if attempt < max_retries:
                print("  Reconnecting and retrying...")
                import time
                time.sleep(5)
                try:
                    ftp.quit()
                except Exception:
                    pass
                ftp = connect_ftp()
            else:
                raise

    return ftp


def extract_tar_xz(tar_path, output_dir):
    """Extract a .tar.xz file to output directory."""
    print(f"  Decompressing {os.path.basename(tar_path)}...")

    with lzma.open(tar_path) as xz_file:
        with tarfile.open(fileobj=xz_file, mode="r") as tar:
            members = [m for m in tar.getmembers() if m.isfile()]
            print(f"  Extracting {len(members)} files...")
            for i, m in enumerate(members, 1):
                local_file = os.path.join(output_dir, m.name)
                os.makedirs(os.path.dirname(local_file), exist_ok=True)
                with tar.extractfile(m) as f_in, open(local_file, "wb") as f_out:
                    shutil.copyfileobj(f_in, f_out)
                print(f"    [{i}/{len(members)}] {m.name}")

    print(f"  Done extracting {os.path.basename(tar_path)}")


def main():
    os.makedirs(LOCAL_DIR, exist_ok=True)
    os.makedirs(TEMP_DIR, exist_ok=True)

    total = len(FILES)
    for i, (remote_components, is_tar) in enumerate(FILES, 1):
        filename = remote_components[-1]
        print(f"\n{'='*60}")
        print(f"File {i}/{total}: {filename}")
        print(f"{'='*60}")

        try:
            # Fresh FTP connection for each file to avoid timeouts
            ftp = connect_ftp()

            if is_tar:
                # Download to temp, then extract
                temp_path = os.path.join(TEMP_DIR, filename)
                ftp = download_to_disk(ftp, remote_components, temp_path)
                try:
                    ftp.quit()
                except Exception:
                    pass

                extract_tar_xz(temp_path, LOCAL_DIR)

                # Remove temp file after extraction
                os.remove(temp_path)
                print(f"  Cleaned up temp file: {filename}")
            else:
                # Download directly to output dir
                local_path = os.path.join(LOCAL_DIR, filename)
                ftp = download_to_disk(ftp, remote_components, local_path)
                try:
                    ftp.quit()
                except Exception:
                    pass

        except Exception as e:
            print(f"\n  ERROR: {e}")
            print("  Skipping this file. Re-run to retry.")
            try:
                ftp.quit()
            except Exception:
                pass

    # Clean up temp dir
    try:
        os.rmdir(TEMP_DIR)
    except Exception:
        pass

    print(f"\n{'='*60}")
    print("Download complete!")
    print(f"Files saved in: {LOCAL_DIR}")
    print(f"{'='*60}")

    # Show what we got
    for root, dirs, files in sorted(os.walk(LOCAL_DIR)):
        rel = os.path.relpath(root, LOCAL_DIR)
        if rel == ".":
            rel = "fes2014/"
        else:
            rel = f"  {rel}/"
        nc_files = [f for f in sorted(files) if f.endswith(".nc")]
        other_files = [f for f in sorted(files) if not f.endswith(".nc")]
        if nc_files or other_files:
            print(f"\n{rel}")
            for f in other_files:
                print(f"    {f}")
            if nc_files:
                print(f"    {len(nc_files)} NetCDF files: {nc_files[0]} ... {nc_files[-1]}")


if __name__ == "__main__":
    main()
