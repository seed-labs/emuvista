[out:json][timeout:25];
(
  way[highway](around:700,30.306,120.08075);
  wr[natural~"^(water|wetland|wood|grassland|scrub|sand|beach)$"](around:700,30.306,120.08075);
  wr[landuse~"^(grass|meadow|forest)$"](around:700,30.306,120.08075);
  wr[leisure~"^(park|garden|pitch|track)$"](around:700,30.306,120.08075);
  wr[surface](around:700,30.306,120.08075);
  wr["area:highway"](around:700,30.306,120.08075);
  wr[waterway=riverbank](around:700,30.306,120.08075);
  node[barrier=gate](around:700,30.306,120.08075);
  nwr[building][building!=no](around:700,30.306,120.08075);
  nwr[shop](around:700,30.306,120.08075);
  nwr[amenity](around:700,30.306,120.08075);
  nwr[tourism~"^(hotel|hostel|museum|guest_house)$"](around:700,30.306,120.08075);
  nwr[office](around:700,30.306,120.08075);
);
out geom;
