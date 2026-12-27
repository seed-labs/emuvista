[out:json][timeout:25];
(
  way[highway](around:700,30.26655,120.11692);
  wr[natural~"^(water|wetland|wood|grassland|scrub|sand|beach)$"](around:700,30.26655,120.11692);
  wr[landuse~"^(grass|meadow|forest)$"](around:700,30.26655,120.11692);
  wr[leisure~"^(park|garden|pitch|track)$"](around:700,30.26655,120.11692);
  wr[surface](around:700,30.26655,120.11692);
  wr["area:highway"](around:700,30.26655,120.11692);
  wr[waterway=riverbank](around:700,30.26655,120.11692);
  node[barrier=gate](around:700,30.26655,120.11692);
  nwr[building][building!=no](around:700,30.26655,120.11692);
  nwr[shop](around:700,30.26655,120.11692);
  nwr[amenity](around:700,30.26655,120.11692);
  nwr[tourism~"^(hotel|hostel|museum|guest_house)$"](around:700,30.26655,120.11692);
  nwr[office](around:700,30.26655,120.11692);
);
out geom;
