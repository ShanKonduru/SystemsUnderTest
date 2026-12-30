export const PRODUCTS = [
  { slug: 'reading-lamp', name: 'Reading lamp', price: '48.00', colour: '#c98a2b', alt: 'Brass reading lamp with a round shade',
    text: 'A brass lamp with a dimmer on the cord.' },
  { slug: 'enamel-mug', name: 'Enamel mug', price: '12.50', colour: '#2f6f8f', alt: 'Blue enamel mug with a white rim',
    text: 'A 350 ml mug that survives being dropped.' },
  { slug: 'wool-blanket', name: 'Wool blanket', price: '86.00', colour: '#8a3b4a', alt: 'Dark red wool blanket, folded',
    text: 'Woven from undyed and red wool, 130 by 180 cm.' },
  { slug: 'oak-stool', name: 'Oak stool', price: '64.00', colour: '#7a5a34', alt: 'Three-legged oak stool',
    text: 'Solid oak, oiled, 45 cm high.' },
];
export const product = (slug) => PRODUCTS.find((p) => p.slug === slug);
