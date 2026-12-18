export const embeddingMetrics={
  cosine:{label:'Cosine similarity',help:'Higher is more similar. Range −1 to 1; ignores vector magnitude.',lower:false,min:-1,max:1},
  cosine_distance:{label:'Cosine distance',help:'Lower is more similar. Range 0 to 2; equal to 1 minus cosine similarity.',lower:true,min:0,max:2},
  euclidean:{label:'Euclidean distance',help:'Lower is more similar. Distance between vectors, including magnitude; starts at 0.',lower:true,min:0,max:Infinity},
  dot:{label:'Dot product',help:'Higher is more similar. Includes vector magnitude; its scale depends on the model.',lower:false,min:-Infinity,max:Infinity},
}
export const mathOperations={
  add:{label:'Add',group:'Arithmetic',operand:true},subtract:{label:'Subtract',group:'Arithmetic',operand:true},multiply:{label:'Multiply',group:'Arithmetic',operand:true},divide:{label:'Divide',group:'Arithmetic',operand:true},minimum:{label:'Minimum',group:'Arithmetic',operand:true},maximum:{label:'Maximum',group:'Arithmetic',operand:true},
  absolute:{label:'Absolute value',group:'Magnitude & rounding'},round:{label:'Round',group:'Magnitude & rounding'},floor:{label:'Floor',group:'Magnitude & rounding'},ceil:{label:'Ceiling',group:'Magnitude & rounding'},
  power:{label:'Power',group:'Powers & logarithms',operand:true},sqrt:{label:'Square root',group:'Powers & logarithms'},log:{label:'Natural logarithm',group:'Powers & logarithms'},log10:{label:'Base-10 logarithm',group:'Powers & logarithms'},exp:{label:'Exponential',group:'Powers & logarithms'},
  sin:{label:'Sine (radians)',group:'Trigonometry'},cos:{label:'Cosine (radians)',group:'Trigonometry'},tan:{label:'Tangent (radians)',group:'Trigonometry'},asin:{label:'Inverse sine (radians)',group:'Trigonometry'},acos:{label:'Inverse cosine (radians)',group:'Trigonometry'},atan:{label:'Inverse tangent (radians)',group:'Trigonometry'},
}
export const mathOperationGroups=[...new Set(Object.values(mathOperations).map(operation=>operation.group))].map(label=>({label,items:Object.entries(mathOperations).filter(([,operation])=>operation.group===label)}))
