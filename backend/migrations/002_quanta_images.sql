-- Older Quanta social cards point to a retired CloudFront distribution.
UPDATE articles SET image_url=replace(image_url,
 'https://d2r55xnwy6nx47.cloudfront.net/uploads/',
 'https://www.quantamagazine.org/wp-content/uploads/')
WHERE source_domain='quantamagazine.org'
  AND image_url LIKE 'https://d2r55xnwy6nx47.cloudfront.net/uploads/%';
