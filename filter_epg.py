#!/usr/bin/env python3
"""Filter an EPG XML keeping only Brazilian channels.

Usage:
  python filter_epg.py --input epg.xml --output out/
  python filter_epg.py --url "https://..." --output out/

Produces:
  out/epg_filtered.xml
  out/channels.json
"""
import argparse
import xml.etree.ElementTree as ET
from urllib.request import urlopen
import re, json, os

def load_xml_from_file(path):
    return ET.parse(path)

def load_xml_from_url(url):
    with urlopen(url) as r:
        data = r.read()
    return ET.ElementTree(ET.fromstring(data))

def is_brazil_channel(channel_elem, heuristics):
    # heuristics: dict with 'id_patterns', 'name_keywords', 'lang_prefixes'
    chid = channel_elem.get('id','') or ''
    # check id patterns
    for pat in heuristics.get('id_patterns',[]):
        if pat and pat.lower() in chid.lower():
            return True
    # check display-name tags
    for dn in channel_elem.findall('./display-name'):
        name_text = (dn.text or '').strip()
        lang = dn.get('lang','').lower()
        if any(name_text_lower in name_text.lower() for name_text_lower in heuristics.get('name_keywords',[])):
            return True
        if lang and any(lang.startswith(lp) for lp in heuristics.get('lang_prefixes',[])):
            return True
    # check icon
    icon = channel_elem.find('./icon')
    if icon is not None and 'src' in icon.attrib:
        src = icon.get('src','')
        if any(pat in src.lower() for pat in heuristics.get('id_patterns',[])):
            return True
    return False

def filter_epg(tree, heuristics):
    root = tree.getroot()
    # Collect Brazilian channel ids to keep
    channels = root.findall('channel')
    keep_ids = []
    keep_channels = []
    for ch in channels:
        if is_brazil_channel(ch, heuristics):
            keep_ids.append(ch.get('id'))
            keep_channels.append(ch)
    # Build new tree: include only channels in keep_ids and programmes referencing them
    new_root = ET.Element(root.tag, root.attrib)
    # copy channel elements
    for ch in keep_channels:
        new_root.append(ch)
    # copy programme elements that reference kept channels
    for prog in root.findall('programme'):
        if prog.get('channel') in keep_ids:
            new_root.append(prog)
    return ET.ElementTree(new_root), keep_channels

def main():
    p = argparse.ArgumentParser()
    p.add_argument('--input', help='Local epg.xml path')
    p.add_argument('--url', help='URL to epg.xml')
    p.add_argument('--output', required=True, help='Output directory')
    p.add_argument('--config', default='sample_config.json', help='Config file path')
    args = p.parse_args()

    if not args.input and not args.url:
        print('Provide --input or --url')
        return
    if args.input:
        tree = load_xml_from_file(args.input)
    else:
        tree = load_xml_from_url(args.url)

    with open(args.config,'r', encoding='utf-8') as f:
        heuristics = json.load(f)

    new_tree, kept = filter_epg(tree, heuristics)
    os.makedirs(args.output, exist_ok=True)
    out_xml = os.path.join(args.output, 'epg_filtered.xml')
    new_tree.write(out_xml, encoding='utf-8', xml_declaration=True)

    # write channels.json
    channels_meta = []
    for ch in kept:
        entry = {
            'id': ch.get('id'),
            'display_names': [{ 'lang': dn.get('lang',''), 'text': (dn.text or '').strip() } for dn in ch.findall('display-name')],
            'icon': ch.find('icon').get('src') if ch.find('icon') is not None else None
        }
        channels_meta.append(entry)
    with open(os.path.join(args.output,'channels.json'), 'w', encoding='utf-8') as f:
        json.dump(channels_meta, f, ensure_ascii=False, indent=2)

    print('Wrote:', out_xml)
    print('Channels count:', len(channels_meta))

if __name__ == '__main__':
    main()
