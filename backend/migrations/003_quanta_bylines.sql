UPDATE articles SET author=regexp_replace(author,
 ' (January|February|March|April|May|June|July|August|September|October|November|December) [0-9]{1,2}$','')
WHERE source_domain='quantamagazine.org' AND added_by='seed';
