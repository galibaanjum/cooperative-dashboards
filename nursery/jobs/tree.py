"""Parser for T3's folder tree page (the jstree HTML behind /ajax/breeders/get_trials_with_folders_cached).

It keeps every node's ancestry, so a trial can be traced to the folder and breeding program it sits under. The research
audit uses the same parser; if one changes, change the other.
"""
import json
from html.parser import HTMLParser


class Tree(HTMLParser):
    """Retain ancestry, including programs and folders with no studies."""
    def __init__(self):
        super().__init__()
        self.stack, self.nodes, self.anchor = [], [], False

    def handle_starttag(self, tag, attrs):
        """Each <li> is a node (program, folder or study) under the ones still open; its link holds the URL."""
        a = dict(attrs)
        if tag == 'li':
            node = dict(id=a.get('id', ''), type=json.loads(a.get('data-jstree', '{}')).get('type', ''), name='', url='', ancestors=[(x['type'], x['id'], x['name']) for x in self.stack])
            self.stack.append(node)
            self.nodes.append(node)
        elif tag == 'a' and self.stack:
            self.anchor = True
            self.stack[-1]['url'] = a.get('href', '')

    def handle_data(self, data):
        """Link text is the node's name."""
        if self.anchor and self.stack:
            self.stack[-1]['name'] += data

    def handle_endtag(self, tag):
        """Closing an <li> leaves that node."""
        if tag == 'a':
            self.anchor = False
        elif tag == 'li':
            self.stack.pop()
